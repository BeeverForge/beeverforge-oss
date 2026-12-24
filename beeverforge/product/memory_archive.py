"""What the product role remembers about a project, carried from one deployment to another.

A PROJECT MOVES, AND ITS MEMORY STAYED BEHIND. A new host, a lost host, a new engine: the registry
entry is written again on the new deployment and the context repository is cloned again, because
it is git — and everything else the role remembers lived in the old deployment's own stores, so
the role on the new one met the project as a stranger. `beeverforge project forget` already knows
every one of those stores (`product/forget.py`); this is the same list read the other way: one
archive out, and an import that refuses to write over what is already there.

THE LAYERS ARE FORGET'S, NOT A COPY OF THEM. `LAYERS` is `forget.LAYERS`, the same tuple, and every
layer in it has a door here — what is carried and how, or the sentence that says why it is not —
so a layer added to forget and not here fails the export by name (`Uncarriable`) and a test, rather
than leaving its memory on the old host with nothing said.

    layer            carried as                                     restored through
    ───────────────  ─────────────────────────────────────────────  ──────────────────────────────
    conversations    the transcript's rows (the product's partition the store's own write, the
                     and every member's old one), the files sent in  row's own key; the files
                     them and the names given to them               under the product's state
    loops            the ledger's rows                              the store's own write
    records          the rows of `forget.RECORD_KINDS`              the store's own write
    intake           the case, telling and plan files               each file under its own lock
    engine, closed cards, context, processes: not carried, each with its sentence (`NOT_CARRIED`)

WHAT IS NOT IN IT. The index lines, the search record and the recall indexes are derived from the
conversations (ADR-0053 D6) and the next read rebuilds them; no credential is carried: every text
the archive holds goes through the same redactor a facts file does (`model.scrub_credentials`),
the text files people sent included: one the redactor changes is carried under its new digest, and
its name and the turns that sent it follow (two files that redact to the same bytes are one
file, every conversation keeping its name for it). Every file is then read whole
(`sent_file_scan`): inflated, decoded and as the deployment's reading rows read it. One that
still holds a credential cannot be redacted without breaking it, and one that cannot be read
whole cannot be vouched for, so either refuses the export by name, with the remedy; every other
file is carried as it was sent, named by its own digest. A picture's pixels are not read.

ONE ARCHIVE, CHECKED BEFORE ANYTHING IS WRITTEN. A gzipped tar: `manifest.json` (the layers, their
counts, the core that wrote it, the digest of every member and the manifest's own digest) and one
member per layer. An import reads it whole and refuses a member whose digest differs, a member the
manifest does not list, a manifest whose own digest differs, and an archive from a newer core than
its own — before any store is touched.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import tarfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, cast

from beeverforge.product import forget

if TYPE_CHECKING:
    from beeverforge.memory.transcript import Partition

log = logging.getLogger("beeverforge.product.memory_archive")

#: THE LAYERS FORGET FORGETS, the same object: the one list of what the product role remembers.
LAYERS = forget.LAYERS

#: The archive's own shape. A later shape is a newer core's, refused like one.
FORMAT = 1
MANIFEST = "manifest.json"

#: Why a reason is refused, in the word a program branches on (`actions.base.REASONS`).
MISMATCH, NEWER = "archive_mismatch", "archive_newer"

#: What `project_memory_import` says the worker and the panel still hold — forget's own sentence:
#: the same processes hold the same copies, whichever way the stores changed under them.
RESTART_SENTENCE = forget.RESTART_SENTENCE


class Uncarriable(RuntimeError):
    """A layer this deployment cannot read out or write back — its sentence names what and why."""


class BadArchive(ValueError):
    """An archive that is not imported: `reason` is `MISMATCH` or `NEWER`, the text its sentence."""

    def __init__(self, reason: str, sentence: str) -> None:
        super().__init__(sentence)
        self.reason = reason


# ── the rows a layer keeps in the metrics store ─────────────────────────────────────────────────

def _sink():
    """The deployment's metrics store, when it can read a project's rows back by their key and
    write one under the key it had — else `Uncarriable`, naming it."""
    from beeverforge.observability.metrics import KeyedSink
    from beeverforge.observability.registry import deployment_metrics_sink

    sink = deployment_metrics_sink()
    if not isinstance(sink, KeyedSink):
        raise Uncarriable(f"this deployment's metrics store ({type(sink).__name__}) cannot read a "
                          f"project's rows back by their key, so the conversations, loops and "
                          f"records in it cannot be carried — run a store that can (the shipped "
                          f"`sqlite` one does)")
    return sink


def _live(row: dict, now: float) -> bool:
    """A row retention has not expired yet — an expired one is forgotten already, not carried."""
    expires = row.get("expires_at")
    return expires is None or (isinstance(expires, int | float) and expires > now)


def _rows(partitions, kinds) -> list[dict]:
    """Every live row of `kinds` under each of `partitions`, in key order."""
    sink, now = _sink(), time.time()
    out: list[dict] = []
    for pk in dict.fromkeys(partitions):
        out += [r for r in sink.records_under(pk, "") if r.get("kind") in kinds and _live(r, now)]
    return out


def _held_rows(partitions, kinds) -> int:
    return len(_rows(partitions, kinds))


def _write_rows(rows: list[dict]) -> int:
    """Each row written back under the key it had — a time-keyed row through the store's own
    `record`, a row keyed by its writer (a card's record) through `record_if_absent`. RAISES on a
    row that did not land: a restore that lost a row is never reported as done."""
    from beeverforge.observability.metrics import MetricRecord

    sink = _sink()
    fields = MetricRecord.model_fields
    for row in rows:
        rec = MetricRecord(**{k: v for k, v in row.items() if k in fields})
        key = str(row.get("sk") or "")
        if key == rec.dynamo_key()["sk"]:
            landed = sink.record(rec)
        else:
            landed = sink.record_if_absent(rec, key=key)
        if not landed:
            raise RuntimeError(f"a {rec.kind} row of {rec.project} did not land in the metrics "
                               f"store (key {key}) — nothing after it was written")
    return len(rows)


# ── what a text may hold ────────────────────────────────────────────────────────────────────────

def _scrubbed(value):
    """`value` with every string through the redactor — at any depth, keys left as they are."""
    from beeverforge.product.model import scrub_credentials

    if isinstance(value, str):
        return scrub_credentials(value)
    if isinstance(value, dict):
        return {k: _scrubbed(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_scrubbed(v) for v in value]
    return value


def _json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8")


# ── the layers ──────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Door:
    """How one layer is carried: read out as `(document, files, counts)`, counted where it is
    held, cleared through forget's own door, and written back. A layer that is not carried has
    `not_carried`, the sentence the manifest and the import say for it, and nothing else."""

    read: Callable[..., Any] = lambda *_a: ({}, {}, {})
    held: Callable[..., Any] = lambda *_a: {}
    write: Callable[..., Any] = lambda *_a: {}
    #: `(partitions, kinds)` a row of this layer may name for a project — what an import checks
    #: every row of an archive against; None for a layer that carries files and no rows
    rows_of: Callable[..., Any] | None = None
    not_carried: str = ""


def _where(t: forget.Target) -> Partition:
    """The product's partition `t` reads — typed, for the readers here."""
    return cast("Partition", t.where)


def _partitions(t: forget.Target) -> tuple[str, ...]:
    where = _where(t)
    if where.shadowed:
        raise Uncarriable(f"{', '.join(where.shadowed)} also "
                          f"{'writes' if len(where.shadowed) == 1 else 'write'} under the "
                          f"partition of {where.key!r}, so its conversations cannot be told "
                          f"from theirs — rename the registry project that collides, then ask "
                          f"again")
    return tuple(dict.fromkeys((where.key, *where.members)))


def _transcript_kinds() -> set[str]:
    from beeverforge.memory.transcript import TRANSCRIPT_KIND

    return {TRANSCRIPT_KIND}


#: The folders under the product's state that hold what was sent in its conversations and the
#: names given to them — the two `forget.conversations` erases with the rows.
_STATE_PARTS = ("attachments", "sessions")


class _Opened(bytes):
    """A file held readable in memory, read as a path is."""

    def read_bytes(self) -> bytes:
        return bytes(self)


def _state_files(t: forget.Target) -> dict[str, Any]:
    from beeverforge.paths import product_state_dir
    from beeverforge.product import attachments

    root = product_state_dir(_where(t).key)
    # what was sent leaves readable and in the shared layout, sealed or not where it rests
    found: dict[str, Any] = {rel: _Opened(data) for rel, data
                             in attachments.as_kept_before(_where(t).key).items()}
    for part in _STATE_PARTS[1:]:
        folder = root / part
        if not folder.is_dir():
            continue
        for one in sorted(folder.rglob("*")):
            if one.is_file() and not one.name.endswith((".lock", ".part")):
                found[one.relative_to(root).as_posix()] = one
    return found


#: Where the bytes of a file sent in a conversation are kept, each named by its own digest.
_BLOB = "attachments/blobs/"
#: The document types that are text, and redacted as text; every other file is read whole for a
#: credential and carried as it was sent, or refused (`sent_file_scan`).
_TEXT_TYPES = {"text", "markdown", "mermaid", "html", "drawio", "svg", "email"}
#: A byte-order mark, and the codec it says a text file is in.
_BOMS = ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe\x00\x00", "utf-32"),
         (b"\x00\x00\xfe\xff", "utf-32"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"))


def _as_text(data: bytes) -> tuple[str, str] | None:
    """`(text, codec)` for a file that is text — UTF-8, or the Unicode its byte-order mark names
    — None for one that is not."""
    for mark, codec in _BOMS:
        if data.startswith(mark):
            try:
                return data.decode(codec), codec
            except UnicodeDecodeError:
                return None
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return None


def _sent_files(t: forget.Target, found: dict[str, Any]) -> tuple[dict[str, bytes],
                                                                   dict[str, tuple[str, int]]]:
    """The bytes of every file sent in the product's conversations, as they may leave — and the
    files whose bytes changed on the way, `old id → (new id, new size)`.

    NO CREDENTIAL LEAVES IN A FILE EITHER. A text file goes through the redactor like every other
    text here, and one that held a credential is carried redacted under the digest of what is
    left, which is its name. Every file is then read whole (`sent_file_scan`: its bytes, inflated,
    decoded, and as the deployment's reading rows read it): one that still holds a credential —
    inside a Word file, a PDF's page, an e-mail's base64 — cannot be redacted without breaking it,
    and one that cannot be read whole cannot be vouched for, so either refuses the export, naming
    the file and how to discard it. Left out, it would be a file the conversation names and the
    archive does not hold; carried, the credential would leave with it."""
    from beeverforge.product import sent_file_scan as scan
    from beeverforge.product.model import scrub_credentials

    out: dict[str, bytes] = {}
    renamed: dict[str, tuple[str, int]] = {}
    for rel, path in found.items():
        if not rel.startswith(_BLOB):
            continue
        old, data = rel[len(_BLOB):], path.read_bytes()
        kind = _type_of(found, old)
        clean = data
        read = _as_text(data) if kind in _TEXT_TYPES or not kind else None
        if read is not None and scan.holds_a_credential(read[0]):
            text, codec = read
            clean = scrub_credentials(text).encode(codec)
        try:
            hidden = scan.credential_in(clean, kind)
        except scan.Unreadable as why:
            raise Uncarriable(_unread(t, found, old, str(why))) from None
        if hidden:
            raise Uncarriable(_unredactable(t, found, old))
        if clean != data:
            new = hashlib.sha256(clean).hexdigest()
            renamed[old] = (new, len(clean))
            out[_BLOB + new] = clean
            continue
        out[rel] = data
    return out, renamed


def _meta_of(found: dict[str, Any], ident: str) -> dict:
    meta = found.get(f"attachments/{ident}.json")
    try:
        held = json.loads(meta.read_bytes()) if meta else {}
    except (OSError, ValueError):
        held = {}
    return held if isinstance(held, dict) else {}


def _type_of(found: dict[str, Any], ident: str) -> str:
    return str(_meta_of(found, ident).get("type") or "")


def _called(found: dict[str, Any], ident: str) -> str:
    names = sorted(set((_meta_of(found, ident).get("names") or {}).values()))
    return ", ".join(repr(n) for n in names) or "a file"


def _discard(ident: str) -> str:
    return (f"discard it from its conversation (`product_discard_attachment`, attachment "
            f"{ident}), then export again")


def _unredactable(t: forget.Target, found: dict[str, Any], ident: str) -> str:
    return (f"{_called(found, ident)} (attachment {ident}), sent in a conversation of {t.name}, "
            f"holds what looks like a credential where it cannot be redacted without breaking "
            f"the file, so it may not leave in an archive — {_discard(ident)}")


def _unread(t: forget.Target, found: dict[str, Any], ident: str, why: str) -> str:
    return (f"{_called(found, ident)} (attachment {ident}), sent in a conversation of {t.name}, "
            f"cannot be read whole to check it for a credential ({why}), so it may not leave in "
            f"an archive — {_discard(ident)}")


def _read_conversations(t: forget.Target):
    from beeverforge.memory import transcript

    # readable in the archive: the deployment it goes to seals it under keys of its own
    rows = _scrubbed(transcript.opened(_rows(_partitions(t), _transcript_kinds()),
                                       _where(t).key))
    found = _state_files(t)
    files, renamed = _sent_files(t, found)
    for rel, path in found.items():
        if rel.startswith(_BLOB):
            continue
        meta = json.loads(path.read_bytes())
        # what was SAID about a file (its names, a conversation's title) is text, and goes through
        # the redactor; a file carried redacted is named by its new digest, and sized as it is now
        ident = PurePosixPath(rel).stem
        if rel.startswith("attachments/") and ident in renamed:
            rel = f"attachments/{renamed[ident][0]}.json"
            meta = {**meta, "size": renamed[ident][1]}
        meta = _scrubbed(meta)
        # TWO FILES MAY COME TO ONE DIGEST: two `.env` files differing only in their token redact
        # to the same bytes, or to those of a file somebody sent already clean. One file then, and
        # every conversation that sent either keeps its name for it — a later meta written over
        # an earlier one left a conversation naming a file the import no longer listed
        if rel in files and rel.startswith("attachments/") and isinstance(meta, dict):
            held = json.loads(files[rel])
            meta = {**held, **meta,
                    **{k: {**(held.get(k) or {}), **(meta.get(k) or {})}
                       for k in ("names", "of") if held.get(k) or meta.get(k)}}
        files[rel] = _json(meta)
    for row in rows:
        for sent in (row.get("extra") or {}).get("attachments") or []:
            if isinstance(sent, dict) and sent.get("id") in renamed:
                sent["id"], sent["size"] = renamed[sent["id"]]
    sent_count = sum(1 for rel in files
                     if rel.startswith("attachments/") and rel.endswith(".json"))
    named = sum(1 for rel in files if rel.startswith("sessions/"))
    return ({"rows": rows}, files,
            {"conversation rows": len(rows), "files sent in them": sent_count,
             "people who named them": named})


def _held_conversations(t: forget.Target) -> dict[str, int]:
    return {"conversation rows": _held_rows(_partitions(t), _transcript_kinds()),
            "files kept for them": len(_state_files(t))}


def _write_conversations(t: forget.Target, doc: dict, files: dict[str, bytes]) -> dict[str, int]:
    from beeverforge.paths import product_state_dir
    from beeverforge.util.filelock import lock_beside

    root = product_state_dir(_where(t).key)
    for rel, data in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if not rel.endswith(".json"):
            _write_private(target, data)   # a file's bytes, named by their digest: nobody's lock
            continue
        with lock_beside(target).held(timeout=10.0):   # its names and titles: their store's lock
            _write_private(target, data)
    from beeverforge.memory import transcript
    from beeverforge.product import attachments

    attachments.seal_kept(_where(t).key)
    rows = [transcript.sealed_row(row, _where(t).key) for row in doc.get("rows") or []]
    return {"conversation rows": _write_rows(rows),
            "files": len(files)}


def _ledger_kinds() -> set[str]:
    from beeverforge.memory.store import LEDGER_KIND

    return {LEDGER_KIND}


def _read_loops(t: forget.Target):
    rows = _scrubbed(_rows((t.name,), _ledger_kinds()))
    return {"rows": rows}, {}, {"ledger rows": len(rows)}


def _held_loops(t: forget.Target) -> dict[str, int]:
    return {"ledger rows": _held_rows((t.name,), _ledger_kinds())}


def _write_loops(t: forget.Target, doc: dict, _files) -> dict[str, int]:
    return {"ledger rows": _write_rows(doc.get("rows") or [])}


def _read_records(t: forget.Target):
    rows = _scrubbed(_rows((t.name,), set(forget.RECORD_KINDS)))
    return ({"rows": rows}, {},
            {label: sum(1 for r in rows if r.get("kind") == kind)
             for kind, label in forget.RECORD_KINDS.items()})


def _held_records(t: forget.Target) -> dict[str, int]:
    return {"record rows": _held_rows((t.name,), set(forget.RECORD_KINDS))}


def _write_records(t: forget.Target, doc: dict, _files) -> dict[str, int]:
    return {"record rows": _write_rows(doc.get("rows") or [])}


def _intake_files(project) -> dict[str, Path]:
    """The intake's three stores, by the name each is carried under — the files `forget`'s intake
    layer empties (`case.forget_project`, `events.forget_record`, `plans.forget_project`)."""
    from beeverforge.paths import project_memory_dir
    from beeverforge.product import case, events, plans

    home = Path(project_memory_dir(project))
    return {"cases": home / case.CASES_FILE, "events": home / events.STORE_FILE,
            "plans": home / plans.PLANS_FILE}


def _intake_counts(name: str, raw: dict) -> int:
    if name == "events":
        return len(raw.get("told") or {}) + len(raw.get("seen") or {})
    return len(raw.get(name) or [])


def _read_json(path: Path) -> dict:
    """A store's file as it is on disk — `{}` for none. RAISES on one that cannot be read: an
    unreadable store carried as an empty one is a memory lost with nothing said."""
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path} does not hold the shape its store writes")
    return raw


_INTAKE_LABELS = {"cases": "intake cases", "events": "events told", "plans": "plans"}


def _read_intake(t: forget.Target):
    from beeverforge.product import case

    held = {name: _read_json(path) for name, path in _intake_files(t.project).items()}
    held["cases"] = case.carried(t.project, held["cases"])  # opened before it is scrubbed
    stores = {name: _scrubbed(raw) for name, raw in held.items()}
    return (stores, {}, {_INTAKE_LABELS[name]: _intake_counts(name, raw)
                         for name, raw in stores.items()})


def _held_intake(t: forget.Target) -> dict[str, int]:
    return {_INTAKE_LABELS[name]: _intake_counts(name, _read_json(path))
            for name, path in _intake_files(t.project).items()}


def _write_intake(t: forget.Target, doc: dict, _files) -> dict[str, int]:
    from beeverforge.product import case
    from beeverforge.util.filelock import lock_beside, replace_atomically

    counts: dict[str, int] = {}
    for name, path in _intake_files(t.project).items():
        raw = doc.get(name) or {}
        counts[_INTAKE_LABELS[name]] = _intake_counts(name, raw)
        if not raw:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with lock_beside(path).held(timeout=10.0):
            if name == "cases":
                # FORGET'S STAMP STAYS: a replace forgot the cases here first, and a worker or a
                # panel not restarted since still holds them; the stamp is how its next save is
                # told not to write them back (`case._save`), the imported cases kept because the
                # file holds them
                stamp = max(_read_json(path).get(case.FORGOTTEN) or 0.0,
                            raw.get(case.FORGOTTEN) or 0.0)
                raw = case.arriving(t.project,
                                    {**raw, **({case.FORGOTTEN: stamp} if stamp else {})})
            replace_atomically(path, json.dumps(raw, ensure_ascii=False))
    # THIS PROCESS'S COPY OF THE CASES, DROPPED: the next read loads the file just written. The
    # worker's and the panel's are said (`RESTART_SENTENCE`), as forget says them
    case.drop_copies(t.project)
    return counts


#: Every layer of `LAYERS`, and how it travels. A layer of forget's with no row here is refused by
#: name at export — never carried as nothing.
DOORS: dict[str, Door] = {
    forget.CONVERSATIONS: Door(_read_conversations, _held_conversations, _write_conversations,
                               rows_of=lambda t: (_partitions(t), _transcript_kinds())),
    forget.ENGINE: Door(not_carried=(
        "the durable engine's runs are its own history and stay with it; the next message starts "
        "a new run on the deployment it reaches")),
    forget.LOOPS: Door(_read_loops, _held_loops, _write_loops,
                       rows_of=lambda t: ((t.name,), _ledger_kinds())),
    forget.RECORDS: Door(_read_records, _held_records, _write_records,
                         rows_of=lambda t: ((t.name,), set(forget.RECORD_KINDS))),
    forget.INTAKE: Door(_read_intake, _held_intake, _write_intake),
    forget.CLOSED_CARDS: Door(not_carried=(
        "the cards are the board's: a hosted board is the same board from either deployment, "
        "and a local board moves with its own file, its open cards and numbers with it")),
    forget.CONTEXT: Door(not_carried=(
        "the context repository is git, and is read from its remote by either deployment")),
    forget.PROCESSES: Door(not_carried=(
        "what a process holds is a copy of the layers above, read again after it restarts")),
}


def door(layer: str) -> Door:
    """`layer`'s door — `Uncarriable` for a layer of forget's that has none, so a layer added
    there and not here is said rather than skipped."""
    found = DOORS.get(layer)
    if found is None:
        raise Uncarriable(f"the {layer!r} layer of what the product role remembers has no way to "
                          f"be carried in this core, so nothing was exported — this core is "
                          f"incomplete, report it")
    return found


def carried() -> tuple[str, ...]:
    """The layers an archive holds rows of, in forget's order."""
    return tuple(layer for layer in LAYERS if not door(layer).not_carried)


def _slug(layer: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", layer.lower()).strip("-")


# ── the core that wrote it ──────────────────────────────────────────────────────────────────────

_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[.-]?(dev|a|b|rc)(\d*))?(?:\+.*)?$")
_PRE = {"dev": 0, "a": 1, "b": 2, "rc": 3}


def version_key(version: str) -> tuple[int, ...] | None:
    """`0.3.7.dev0` as something that orders — a development or candidate build before its final
    release — or None for a spelling this cannot read."""
    m = _VERSION.match(str(version or "").strip())
    if m is None:
        return None
    major, minor, patch, pre, n = m.groups()
    stage = (_PRE[pre], int(n or 0)) if pre else (len(_PRE), 0)
    return (int(major), int(minor), int(patch), *stage)


def core_version() -> str:
    import beeverforge

    return str(beeverforge.__version__)


# ── out ─────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Exported:
    """What an export came to: where the archive is, and its manifest."""

    path: Path
    manifest: dict = field(default_factory=dict)

    @property
    def counts(self) -> dict[str, dict[str, int]]:
        return {row["layer"]: row["counts"] for row in self.manifest.get("layers", [])
                if row.get("carried")}


def exports_root() -> Path:
    """Where an export is written when nobody says where: beside the backups `forget` takes, on
    the state volume the registry, the metrics store and the board share."""
    return forget.backups_root().parent / "exports"


def _write_private(path: Path, data: bytes) -> None:
    """`data` at `path`, mode `0600`: what the product role remembers is the clients' words."""
    tmp = path.with_name(path.name + ".part")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
    os.replace(tmp, path)


def _digest(manifest: dict) -> str:
    body = {k: v for k, v in manifest.items() if k != "digest"}
    return hashlib.sha256(_json(body)).hexdigest()


def write_archive(t: forget.Target, *, to: Path | None = None,
                  now: datetime | None = None) -> Exported:
    """Every layer of `LAYERS`, read through its door into one archive at `to` (by default under
    `exports_root()`), and the manifest it carries. RAISES `Uncarriable` for a layer this
    deployment cannot read out, and whatever a store raises — and then no archive is left."""
    members: dict[str, bytes] = {}
    layers: list[dict] = []
    for layer in LAYERS:
        one = door(layer)
        if one.not_carried:
            layers.append({"layer": layer, "carried": False, "counts": {},
                           "said": one.not_carried})
            continue
        doc, files, counts = one.read(t)
        slug = _slug(layer)
        members[f"layers/{slug}.json"] = _json(doc)
        for rel, data in files.items():
            members[f"files/{slug}/{rel}"] = data
        layers.append({"layer": layer, "carried": True, "counts": counts,
                       "member": f"layers/{slug}.json",
                       "files": sorted(f"files/{slug}/{rel}" for rel in files)})
    when = now or datetime.now(UTC)
    manifest = {"format": FORMAT, "project": t.name, "product": _where(t).key,
                "core": core_version(), "exported_at": when.isoformat(), "layers": layers,
                "members": {name: hashlib.sha256(data).hexdigest()
                            for name, data in sorted(members.items())}}
    manifest["digest"] = _digest(manifest)
    stamp = when.strftime("%Y%m%dT%H%M%SZ")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", t.name).strip("._") or "project"
    path = Path(to) if to else exports_root() / f"memory-{safe}-{stamp}.tar.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, data in [(MANIFEST, _json(manifest)), *sorted(members.items())]:
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o600, int(when.timestamp())
            tar.addfile(info, io.BytesIO(data))
    _write_private(path, buffer.getvalue())
    log.warning("BEEVERFORGE_PROJECT_MEMORY_EXPORTED project=%s path=%s %s", t.name, path,
                " ".join(f"{row['layer'].replace(' ', '_')}={sum(row['counts'].values())}"
                         for row in layers if row["carried"]))
    return Exported(path=path, manifest=manifest)


# ── in ──────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Archive:
    """An archive read whole and checked: its manifest, each carried layer's document, and its
    files by the name each is restored under."""

    manifest: dict
    docs: dict[str, dict]
    files: dict[str, dict[str, bytes]]


def _members(path: Path) -> dict[str, bytes]:
    """Every regular member of the tar at `path` — RAISES `BadArchive` for a file that is not
    one, and for a member that is not a plain relative file (a link, a device, `..`)."""
    try:
        with tarfile.open(path, mode="r:*") as tar:
            out: dict[str, bytes] = {}
            for info in tar.getmembers():
                spelled = PurePosixPath(info.name)
                if (not info.isfile() or spelled.is_absolute() or ".." in spelled.parts
                        or info.name in out):
                    raise BadArchive(MISMATCH, f"{path} holds {info.name!r}, which no export "
                                               f"writes — it was not imported; export it again")
                handle = tar.extractfile(info)
                out[info.name] = handle.read() if handle is not None else b""
            return out
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise BadArchive(MISMATCH, f"{path} is not an archive of a project's memory ({exc}) — "
                                   f"nothing was imported; export it again") from exc


def read(path: Path, t: forget.Target) -> Archive:
    """The archive at `path`, checked for `t` before anything is written. RAISES `BadArchive`:
    `MISMATCH` for a manifest or a member whose digest is not the one written, a member the
    manifest does not list, a layer this core does not know, or another project's memory; `NEWER`
    for one a newer core wrote — and `MISMATCH` for any archive of a shape no export writes
    (a format that is no number, layers that are no list, a member that is not JSON): a file
    nobody's export wrote is a mismatch to say, never a failure of the import's own."""
    redo = "nothing was imported; export it again from the deployment it came from"
    try:
        return _read(Path(path), t, redo)
    except BadArchive:
        raise
    except (ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
        raise BadArchive(MISMATCH, f"{path} is not of the shape an export writes "
                                   f"({type(exc).__name__}: {exc}) — {redo}") from None


def _read(path: Path, t: forget.Target, redo: str) -> Archive:
    members = _members(path)
    try:
        manifest = json.loads(members.pop(MANIFEST))
        assert isinstance(manifest, dict)
    except (KeyError, ValueError, AssertionError):
        raise BadArchive(MISMATCH, f"{path} carries no manifest this core can read — "
                                   f"{redo}") from None
    if manifest.get("digest") != _digest(manifest):
        raise BadArchive(MISMATCH, f"the manifest of {path} does not match its digest, so it was "
                                   f"changed after it was written — {redo}")
    listed = manifest.get("members") or {}
    if set(listed) != set(members):
        raise BadArchive(MISMATCH, f"{path} does not hold the members its manifest lists — {redo}")
    for name, data in members.items():
        if hashlib.sha256(data).hexdigest() != listed[name]:
            raise BadArchive(MISMATCH, f"{name} in {path} does not match its digest in the "
                                       f"manifest — {redo}")
    theirs, ours = str(manifest.get("core") or ""), core_version()
    their_key, our_key = version_key(theirs), version_key(ours)
    if their_key is None:
        raise BadArchive(MISMATCH, f"{path} names a core version this cannot read ({theirs!r}) "
                                   f"— {redo}")
    if (our_key is not None and their_key > our_key) or int(manifest.get("format") or 0) > FORMAT:
        raise BadArchive(NEWER, f"{path} was written by core {theirs}, newer than this one "
                                f"({ours}) — nothing was imported; upgrade this deployment first")
    if manifest.get("project") != t.name:
        raise BadArchive(MISMATCH, f"{path} holds the memory of {manifest.get('project')!r}, not "
                                   f"of {t.name!r} — nothing was imported; import it into the "
                                   f"project it was exported from, registered under that name")
    if manifest.get("product") != _where(t).key:
        raise BadArchive(MISMATCH, f"{path} was exported from a project whose product is "
                                   f"{manifest.get('product')!r}, and {t.name!r} here is "
                                   f"{_where(t).key!r} — nothing was imported; point its "
                                   f"`product.docs_repo` at the same context repository")
    docs: dict[str, dict] = {}
    files: dict[str, dict[str, bytes]] = {}
    for row in manifest.get("layers") or []:
        layer = row.get("layer")
        if layer not in LAYERS:
            raise BadArchive(MISMATCH, f"{path} carries a layer this core does not know "
                                       f"({layer!r}) — {redo}")
        if not row.get("carried"):
            continue
        member = str(row.get("member") or "")
        if member not in members:
            raise BadArchive(MISMATCH, f"{path} lists the {layer} layer without its member — "
                                       f"{redo}")
        docs[layer] = json.loads(members[member])
        _check_rows(path, layer, docs[layer], t, redo)
        prefix = f"files/{_slug(layer)}/"
        files[layer] = {}
        for name in row.get("files") or []:
            rel = PurePosixPath(str(name).removeprefix(prefix))
            if (not str(name).startswith(prefix) or name not in members
                    or rel.parts[:1] not in [(p,) for p in _STATE_PARTS]):
                raise BadArchive(MISMATCH, f"{path} lists a file of the {layer} layer outside "
                                           f"where that layer keeps its files — {redo}")
            files[layer][rel.as_posix()] = members[name]
    return Archive(manifest=manifest, docs=docs, files=files)


def _check_rows(path: Path, layer: str, doc, t: forget.Target, redo: str) -> None:
    """Every row of `layer` in an archive, held to what that layer carries for `t` — its project
    (or the product's partition) and its kinds — and an intake to its three stores. RAISES
    `BadArchive(MISMATCH)` otherwise.

    THE DIGESTS DO NOT SAY WHO WROTE AN ARCHIVE. They are plain sha256, which anybody may compute
    again over what they changed, so they prove an archive is whole and nothing about whose rows
    it holds. Each row's own project and kind are what `_write_rows` writes by, so an archive whose
    rows named another project wrote into it, reported as this one's import."""
    if not isinstance(doc, dict):
        raise BadArchive(MISMATCH, f"{path} carries a {layer} layer of no shape an export "
                                   f"writes — {redo}")
    rule = door(layer).rows_of
    if rule is None:
        stray = sorted(set(doc) - set(_INTAKE_LABELS)) or [
            k for k, v in doc.items() if not isinstance(v, dict)]
        if stray:
            raise BadArchive(MISMATCH, f"{path} carries {', '.join(map(repr, stray))} in its "
                                       f"{layer} layer, which that layer does not keep — {redo}")
        return
    partitions, kinds = rule(t)
    rows = doc.get("rows")
    if not isinstance(rows, list) or set(doc) != {"rows"}:
        raise BadArchive(MISMATCH, f"{path} carries a {layer} layer of no shape an export "
                                   f"writes — {redo}")
    for row in rows:
        project = row.get("project") if isinstance(row, dict) else None
        if (not isinstance(row, dict) or project not in partitions
                or row.get("pk", project) != project or row.get("kind") not in kinds
                or not isinstance(row.get("sk"), str) or not row.get("sk")):
            said = (f"of {project!r}, kind {row.get('kind')!r}" if isinstance(row, dict)
                    else "of no shape")
            raise BadArchive(MISMATCH, f"{path} carries a {layer} row {said}, which the {layer} "
                                       f"of {t.name!r} does not hold — {redo}")


def held(t: forget.Target) -> dict[str, dict[str, int]]:
    """What each carried layer already holds for `t` here, by layer — only the layers holding
    something. An import refuses while this is not empty, unless it replaces."""
    out: dict[str, dict[str, int]] = {}
    for layer in carried():
        counts = door(layer).held(t)
        if any(counts.values()):
            out[layer] = {what: n for what, n in counts.items() if n}
    return out


def clear(t: forget.Target, layers) -> list[forget.Went]:
    """`layers` forgotten through forget's own door for each — what `replace` writes over."""
    return [forget.layer(t, layer) for layer in layers]


def restore_layers(t: forget.Target, archive: Archive) -> dict[str, dict[str, int]]:
    """Every carried layer of `archive` written back through its door, in forget's order — the
    counts of each. RAISES on the first layer that would not land, naming the layers that did."""
    from beeverforge.util.causes import first_message

    done: dict[str, dict[str, int]] = {}
    for layer in carried():
        if layer not in archive.docs:
            continue
        try:
            done[layer] = door(layer).write(t, archive.docs[layer], archive.files.get(layer, {}))
        except Exception as exc:
            landed = ", ".join(done) or "none"
            raise RuntimeError(f"the {layer} layer did not land ({first_message(exc)}); the "
                               f"layers written before it: {landed}") from exc
    log.warning("BEEVERFORGE_PROJECT_MEMORY_IMPORTED project=%s %s", t.name,
                " ".join(f"{layer.replace(' ', '_')}={sum(c.values())}"
                         for layer, c in done.items()))
    return done


def busy(flight: forget.Flight, *, nothing: str) -> str:
    """The refusal while something runs on the project — forget's rule, in this verb's words:
    `nothing` is what was not done (`exported`, `imported`)."""
    if flight.unread:
        return (f"cannot tell whether a job or a turn runs on the project — {flight.unread}. "
                f"Nothing was {nothing}; bring the engine up so this can look, then ask again")
    running = [*(f"job {j}" for j in flight.jobs), *(f"a turn in {c}" for c in flight.turns)]
    if running:
        return (f"{', '.join(running)} — running now, and it writes to the layers this reads as "
                f"it moves. Nothing was {nothing}; ask again once nothing runs")
    return ""


def inbox() -> Path:
    """Where an archive sent to the panel is kept for its import — the one folder a caller other
    than the shell may name an archive in."""
    return forget.backups_root().parent / "imports"


__all__ = ["DOORS", "FORMAT", "LAYERS", "MANIFEST", "MISMATCH", "NEWER", "RESTART_SENTENCE",
           "Archive", "BadArchive", "Door", "Exported", "Uncarriable", "busy", "carried", "clear",
           "core_version", "door", "exports_root", "held", "inbox", "read", "restore_layers",
           "version_key", "write_archive"]
