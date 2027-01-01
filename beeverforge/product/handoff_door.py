"""A handoff handed to the deployment over the API: checked, unpacked into the product's import
inbox, and followed by its reference (#263).

NOTHING HERE LANDS ANYTHING. A submission is a folder in the inbox `product_import` already reads
(`importing.inbox`), and landing it is that row's, on the yes of a person the policy allows.

THE ARCHIVE IS HOSTILE INPUT. It is a `.zip`, the one archive the handoff contract reads. Its
directory is bounded before anything parses it, the contract's check refuses it next, and
`unpack` holds its own rules over what it actually writes: the sizes are counted as the bytes
arrive, never taken from a header, and nothing is written outside a directory made for it. The
folder reaches the inbox by one rename, so a reader of the inbox sees all of it or none.
"""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import tempfile
import unicodedata
import uuid
import zipfile
import zlib
from datetime import UTC, datetime
from pathlib import Path

from beeverforge import handoff as contract
from beeverforge.contracts.handoff import (
    MAX_ARCHIVE_BYTES,
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_PATH_CHARS,
    MAX_TOTAL_BYTES,
)
from beeverforge.locks import lock_beside
from beeverforge.product import events, importing
from beeverforge.util.filelock import replace_atomically

log = logging.getLogger("beeverforge.product.handoff_door")

WAITING, LANDED, REFUSED = "waiting", "landed", "refused"
STATES = (WAITING, LANDED, REFUSED)

#: The one archive the door takes, as the contract's check reads it.
ARCHIVES = (".zip",)
#: How large a `.zip`'s own directory may be. It is read whole before one entry can be counted, so
#: it is bounded by its size: room for every file and folder of a handoff at the longest path.
MAX_DIRECTORY_BYTES = 8 * 1024 * 1024
#: How many submissions of one product may wait for a person at once: a credential that only
#: produces must not be able to fill the disk of the deployment.
MAX_WAITING = 20
#: How many refused ones are remembered: past it the oldest is forgotten, for the same reason.
MAX_REFUSED = 100
#: Beside the submissions in the inbox, hidden: their records, and where one is unpacked.
_RECORDS, _STAGING = ".submissions", ".staging"
_REFERENCE = re.compile(r"sub-[0-9a-f]{32}")
_STAGED = re.compile(r"[0-9a-f]{32}\.zip")
_CHUNK = 1 << 20
_WAIT_SECONDS = 30.0

#: Said wherever a producer may be naming a product that is not there yet: the row that starts one
#: changes the installation, which no producer credential may.
STARTED_BEFORE_CODE = ("A product that does not exist yet is started before its code with "
                       "`product_start`, which only an administrator of this deployment runs; "
                       "submit again once it has been started.")


class Refused(ValueError):
    """An archive the door does not take. `verdict` is the contract's word for it."""

    def __init__(self, sentence: str, *, verdict: str = contract.REFUSE,
                 findings: tuple[str, ...] = ()) -> None:
        super().__init__(sentence)
        self.sentence, self.verdict = sentence, verdict
        self.findings = findings or (sentence,)


def uploads() -> Path:
    """Where the panel keeps an upload while one row reads it. It holds nothing between calls."""
    from beeverforge.product import forget

    where = forget.backups_root().parent / "handoff-uploads"
    where.mkdir(parents=True, exist_ok=True)
    return where


def new_upload() -> Path:
    return uploads() / f"{uuid.uuid4().hex}.zip"


def staged(name: str) -> Path | None:
    """The upload a row was handed by its name, or None. A NAME THIS DOOR MADE AND NEVER A PATH: a
    caller over the API must not be able to make a row read a file of the server's."""
    if not _STAGED.fullmatch(str(name or "")):
        return None
    path = uploads() / name
    return path if path.is_file() and not path.is_symlink() else None


def unpack(archive: Path, into: Path) -> None:
    """Every file of the `.zip` `archive` written under `into`, an empty directory, or `Refused`."""
    try:
        _bounded_directory(archive)
        with zipfile.ZipFile(archive) as source:
            _unpack(source, into)
    except Refused:
        raise
    except (EOFError, zipfile.BadZipFile, RuntimeError, NotImplementedError, ValueError,
            zlib.error) as exc:
        log.info("an archive could not be read (%s)", type(exc).__name__)
        raise Refused("the archive is not a readable .zip", verdict=contract.UNREADABLE) from None
    except OSError as exc:
        if exc.errno != errno.ENAMETOOLONG:
            raise
        raise Refused("a path of the archive is longer than a file name may be") from None


def _bounded_directory(archive: Path) -> None:
    try:
        with open(archive, "rb") as handle:
            end = zipfile._EndRecData(handle)  # the reader `ZipFile` sizes the directory by
    except zipfile.BadZipFile:
        end = None
    if end is None:
        raise Refused("the archive is not a readable .zip", verdict=contract.UNREADABLE)
    if end[zipfile._ECD_SIZE] > MAX_DIRECTORY_BYTES:
        raise Refused(f"the archive's directory is larger than the {MAX_DIRECTORY_BYTES} bytes "
                      f"a handoff of {MAX_FILES} files needs")


def _unpack(source: zipfile.ZipFile, into: Path) -> None:
    infos = source.infolist()
    if len(infos) > 2 * MAX_FILES:
        raise Refused(f"the archive holds more than {2 * MAX_FILES} files and folders")
    #: every name taken so far, folded as a file system that ignores case reads it
    taken: dict[str, tuple[str, bool]] = {}
    files = total = 0
    for info in infos:
        raw = info.filename
        if info.is_dir() and all(part in ("", ".") for part in raw.split("/")) \
                and not raw.startswith("/"):
            continue
        name = contract._normal_path(raw)
        if not name:
            raise Refused(f"{contract._shown(raw)} is not a relative path inside the handoff")
        if len(name) > MAX_PATH_CHARS:
            raise Refused(f"a path is over the {MAX_PATH_CHARS}-character limit")
        kind = stat.S_IFMT(info.external_attr >> 16)
        if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise Refused(f"{name} is a link or a device; a handoff holds only files")
        if info.flag_bits & 0x1:
            raise Refused(f"{name} is encrypted; a handoff is read without a password")
        parts = name.split("/")
        for depth in range(1, len(parts) + 1):
            prefix = "/".join(parts[:depth])
            folder = info.is_dir() or depth < len(parts)
            key = unicodedata.normalize("NFC", prefix).casefold()
            held = taken.setdefault(key, (prefix, folder))
            if held != (prefix, folder):
                raise Refused(f"{prefix} and {held[0]} cannot both be in one folder")
            if not folder and depth == len(parts) and (into / prefix).exists():
                raise Refused(f"{name} appears more than once in the archive")
        if info.is_dir():
            (into / name).mkdir(parents=True, exist_ok=True)
            continue
        files += 1
        if files > MAX_FILES:
            raise Refused(f"the archive holds more than {MAX_FILES} files")
        (into / name).parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with source.open(info) as data, open(into / name, "xb") as out:
            while chunk := data.read(_CHUNK):
                size += len(chunk)
                total += len(chunk)
                if size > MAX_FILE_BYTES:
                    raise Refused(f"{name} is over the {MAX_FILE_BYTES}-byte limit for one file")
                if total > MAX_TOTAL_BYTES:
                    raise Refused(f"the files are over the {MAX_TOTAL_BYTES}-byte limit together")
                out.write(chunk)


def examine(archive: Path, into: Path, *, language: str | None = None) \
        -> tuple[importing.Brought, list[str]]:
    """`(what the import would read, the contract's notes)` for `archive` unpacked under `into`,
    or `Refused`: the contract's check, then `unpack`, then the import's own reading, so what is
    taken here is not refused by its folder when a person comes to import it.

    A check that fails itself raises `HandoffCheckError`, never a refusal."""
    from beeverforge.product.voice import import_said

    _bounded_directory(archive)
    result = contract.check(archive)
    if result.verdict != contract.TAKE:
        findings = tuple(f"{f.file}: {f.sentence}" for f in result.findings)
        raise Refused(" ".join(findings[:5]), verdict=result.verdict, findings=findings)
    unpack(archive, into)
    try:
        brought = importing.read(into)
    except importing.NotImportable as exc:
        raise Refused(import_said(exc.reason, language=language,
                                  **{**exc.values, "name": "the archive"})) from None
    if brought.refusals:
        raise Refused(import_said("contradicts_itself", language=language,
                                  errors="; ".join(brought.refusals[:3])))
    return brought, result.notes


def check(archive: Path) -> list[str]:
    """The dry run: `examine` in a directory that is removed however it ends; the notes."""
    scratch = Path(tempfile.mkdtemp(prefix="check-", dir=uploads()))
    try:
        return examine(archive, scratch)[1]
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


# ── the submissions ──────────────────────────────────────────────────────────────────────────────

def reference(project: str, archive: Path) -> str:
    """The same archive for the same project is the same submission, whoever sends it and when."""
    digest = hashlib.sha256()
    with open(archive, "rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    said = f"{project}\0{digest.hexdigest()}".encode()
    return "sub-" + hashlib.sha256(said).hexdigest()[:32]


def _record_file(project, ref: str) -> Path:
    return importing.inbox(project) / _RECORDS / f"{ref}.json"


def _read_record(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    return data if isinstance(data, dict) else None


def _write_record(path: Path, record: dict) -> dict:
    """`record` kept, and returned — unless a landed one is there, which nothing replaces."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with lock_beside(path.parent).held(timeout=_WAIT_SECONDS):
        held = _read_record(path)
        if held and held.get("state") == LANDED:
            return held
        replace_atomically(path, json.dumps(record, indent=1, sort_keys=True))
    return record


def _forget_old_refusals(box: Path) -> None:
    refused = []
    for path in (box / _RECORDS).glob("sub-*.json"):
        one = _read_record(path)
        if not one or one.get("state") != REFUSED:
            continue
        try:
            refused.append((path.stat().st_mtime_ns, path))
        except FileNotFoundError:
            continue  # another call trimmed it meanwhile
    # one lock for the product's records: a file of its own each would outlive its record
    for _at, path in sorted(refused)[:max(0, len(refused) - MAX_REFUSED)]:
        with lock_beside(path.parent).held(timeout=_WAIT_SECONDS):
            held = _read_record(path)
            if held and held.get("state") == REFUSED:  # not sent again and taken meanwhile
                path.unlink(missing_ok=True)


def _waiting(box: Path) -> int:
    held = (_read_record(path) for path in (box / _RECORDS).glob("sub-*.json"))
    return sum(1 for one in held if one and one.get("state") == WAITING
               and (box / str(one.get("reference"))).is_dir())


def _no_room(record: dict) -> dict:
    # not kept: the same archive is taken once a person has imported one of those that wait —
    # so no reference is given, which the status read would not find
    return {**record, "reference": "", "state": REFUSED,
            "sentence": f"{MAX_WAITING} submissions already wait for a person in this "
                        f"product; send it again once one of them has been imported"}


def submit(project, archive: Path) -> dict:
    """`archive` submitted to `project`: its record, waiting for a person or refused with the
    sentence. Writes nothing outside the product's import inbox."""
    ref = reference(project.name, archive)
    path = _record_file(project, ref)
    box = importing.inbox(project)
    held = _read_record(path)
    if held and (held.get("state") == LANDED
                 or held.get("state") == WAITING and (box / ref).is_dir()):
        return held
    record = {"project": project.name, "reference": ref, "import_id": "", "digest": "",
              "submitted_at": datetime.now(UTC).isoformat(timespec="seconds")}
    if _waiting(box) >= MAX_WAITING:
        return _no_room(record)
    (box / _STAGING).mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=box / _STAGING))
    try:
        os.chmod(staging, 0o755)  # the other half of a deployment reads it
        try:
            brought, _notes = examine(archive, staging,
                                      language=getattr(project, "language", None))
        except Refused as exc:
            kept = _write_record(path, {**record, "state": REFUSED, "sentence": exc.sentence})
            _forget_old_refusals(box)
            return kept
        # COUNTED AGAIN, AND KEPT, AS ONE STEP: others passed the count above while this one
        # was unpacked
        with lock_beside(box / ".waiting").held(timeout=_WAIT_SECONDS):
            held = _read_record(path)
            if not (held and held.get("state") == WAITING and (box / ref).is_dir()) \
                    and _waiting(box) >= MAX_WAITING:
                return _no_room(record)
            try:
                os.rename(staging, box / ref)
            except OSError:
                if not (box / ref).is_dir():
                    raise
                # the same archive sent twice at once: the other call's folder holds these bytes
            return _write_record(path, {**record, "state": WAITING, "sentence": "",
                                        "digest": brought.digest})
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def submission(project, ref: str) -> dict | None:
    """The record of `ref` as submitted to this project, or None — another project's included,
    where two projects share one product's inbox."""
    if not _REFERENCE.fullmatch(str(ref or "")):
        return None
    held = _read_record(_record_file(project, ref))
    return held if held and held.get("project") == project.name else None


def settle(project, brought: importing.Brought, result) -> None:
    """What an import a person said yes to means for the submissions that brought the same files:
    landed, with the import's id — or refused, when the product already holds all of it and no
    import was ever recorded. A landed one's folder is removed and its record stays. Never raises:
    the import stands whatever this did."""
    try:
        if not getattr(result, "ok", False):
            return
        ident = str((getattr(result, "record", None) or {}).get("id") or "")
        ref = str(getattr(result, "ref", "") or "")
        if not ident and ref.endswith(importing.RECORD_FILE):
            ident = Path(ref).parent.name
        plan = getattr(result, "plan", None)
        if ident:
            change = {"state": LANDED, "import_id": ident, "sentence": ""}
        elif plan is not None and not plan.lands_anything:
            change = {"state": REFUSED, "sentence": str(getattr(result, "detail", "") or "")}
        else:
            return
        box = importing.inbox(project)
        # kept while the room is still to be told: running the import again tells it, from here
        spent = bool(ident) and not events.import_still_to_tell(project, ident)
        for path in (box / _RECORDS).glob("sub-*.json"):
            held = _read_record(path)
            if not held or held.get("digest") != brought.digest:
                continue
            if held.get("state") == WAITING:
                held = _write_record(path, {**held, **change})
            if spent and held.get("state") == LANDED and _REFERENCE.fullmatch(path.stem):
                shutil.rmtree(box / path.stem, ignore_errors=True)
    except Exception:  # noqa: BLE001 — a status that stayed behind is said again by a later import
        log.warning("[%s] the submissions were not settled after an import",
                    getattr(project, "name", "?"), exc_info=True)


def accepted() -> dict:
    """What this deployment accepts, for a producer that has named no product."""
    from beeverforge.contracts import handoff as limits

    return {"schemas": list(limits.SUPPORTED_SCHEMAS), "schema": limits.SCHEMA,
            "former_schema_read_until": str(limits.FORMER_READ_UNTIL),
            "archives": list(ARCHIVES),
            "limits": {"MAX_ARCHIVE_BYTES": MAX_ARCHIVE_BYTES,
                       **{name: getattr(limits, name) for name in (
                           "MAX_FILES", "MAX_TOTAL_BYTES", "MAX_FILE_BYTES", "MAX_PATH_CHARS",
                           "MAX_QUESTIONS", "MAX_ORDER", "MAX_ANSWERS", "MAX_NAME",
                           "MAX_LANGUAGE", "MAX_QUESTION", "MAX_ASK", "MAX_ANSWER")}},
            "states": list(STATES)}
