"""A caller's filing key, and the proof a card carries of it (#1170, #1171).

A script, a chat add-on or a front end that files a defect or a ticket may send its own key with
the call. The same row, the same normalised parameters and the same caller sending the same key
again files nothing and answers the card the first call filed. One file per project under the
product's state directory records the key, the subject, the content digest, the card ref, the
state and the time — never a word the person wrote. It is written whole and atomically under its
own lock, as the product's other state files are.

A key that is in flight is refused rather than waited on. A pending record older than the row's
write bound is settled by reading the board for the card's `filing_key` proof: found, it answers
that card; not found, the record is dropped and the call files. The proof is
`HMAC-SHA256(deployment secret, project | subject | key)` and is read through the credential
store under `BEEVERFORGE_FILING_KEY_SECRET`, generated beside the registry on first use when the
deployment declares none. The secret never reaches a card, a record, a log line or a message.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.util.filelock import Waited, lock_beside, replace_atomically

log = logging.getLogger("beeverforge.product.filing_keys")

#: The deployment credential the card proof is keyed with, and the file made on first use when a
#: deployment declares none — the shape `gate_seal` uses for the key it seals a gate's answer with.
VARIABLE = "BEEVERFORGE_FILING_KEY_SECRET"
FILENAME = "filing.key"

#: How long a key is kept. At six days its repeat still answers the card; at seven it has expired
#: and a call with it files again.
TTL_SECONDS = 7 * 24 * 60 * 60
#: The most live keys one project holds. Nothing is dropped early to make room, so no caller can
#: push out another caller's young key.
MAX_KEYS = 10_000
#: The bound on a pending record before a retry settles it by reading the board. It is longer than
#: a tracker write can reasonably take, so a second call in that window is refused in flight.
WRITE_BOUND_SECONDS = 60.0
#: How long a write waits for the store's own lock before it is refused as unavailable.
LOCK_SECONDS = 10.0

PENDING = "pending"
SETTLED = "settled"

KEY_SHAPE = re.compile(r"[A-Za-z0-9._:-]{8,128}\Z")

_FIELDS = ("key", "subject", "digest", "card", "state", "at")


class Unavailable(RuntimeError):
    """The key, the secret or its store could not be read or written: a keyed call refuses."""

    def __init__(self, sentence: str) -> None:
        self.sentence = sentence
        super().__init__(sentence)


@dataclass(frozen=True)
class Decision:
    """What the store decided for one keyed call."""

    kind: str
    card: str = ""
    cards: tuple[str, ...] = ()
    unplaced: str = ""
    lost: tuple[int, ...] = ()
    digest: str = ""
    original_at: float = 0.0
    claimed_at: float = 0.0
    expires_at: float = 0.0


def _now() -> float:
    return time.time()


def valid_key(text: str) -> bool:
    """Whether `text` is a key: 8 to 128 characters of letters, digits and `._:-`."""
    return bool(KEY_SHAPE.fullmatch(str(text or "")))


def subject_of(by) -> str:
    """The caller a key belongs to: its id, or an anonymous credential's own name."""
    if isinstance(by, str):
        return by.strip() or "anonymous"
    return (str(getattr(by, "id", "") or "").strip()
            or str(getattr(by, "display", "") or "").strip()
            or "anonymous")


def content_digest(row: str, **params) -> str:
    """The digest of one row's normalised parameters, with the row it is for."""
    text = json.dumps({"row": row, "params": params}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def when(epoch: float) -> str:
    """A moment a person reads, UTC, to the second."""
    return datetime.fromtimestamp(float(epoch), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _product_of(project) -> str:
    from beeverforge.product.key import product_key

    try:
        return product_key(project)
    except AttributeError:
        return f"project:{getattr(project, 'name', '') or ''}"


def store_path(project) -> Path:
    """One file per project in the product's state directory."""
    from beeverforge.paths import journal_stem, product_state_dir

    name = str(getattr(project, "name", "") or "")
    return product_state_dir(_product_of(project)) / f"filing_keys-{journal_stem(name)}.json"


def secret_path() -> Path:
    """Beside the registry when one is declared, else the operator's own directory."""
    registry = (os.environ.get("BEEVERFORGE_REGISTRY") or "").strip()
    if registry:
        return Path(registry).expanduser().parent / FILENAME
    from beeverforge import namespace

    return namespace.operator_path(FILENAME)


def _secret() -> bytes:
    """The deployment secret a card's proof is computed with.

    A declared value comes through the credential store. When none is declared the first process
    to need one makes `filing.key` beside the registry, 0600, and both halves of a deployment that
    share that directory read it. A refused key is never replaced by another one."""
    from beeverforge.adapters.credential_store.registry import lookup

    found = lookup(VARIABLE)
    if found.refused:
        raise Unavailable(f"the filing key secret {VARIABLE} is refused by the credential store — "
                          f"{found.refused}; nothing was filed")
    declared = (found.value or "").strip()
    if declared:
        return declared.encode()
    path = secret_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        token = secrets.token_hex(32)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{FILENAME}-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(token)
                out.flush()
                os.fsync(out.fileno())
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
        finally:
            Path(tmp).unlink(missing_ok=True)
        text = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise Unavailable("the filing key secret could not be read — nothing was filed; check the "
                          f"credential store for {VARIABLE}") from exc
    if not text:
        raise Unavailable("the filing key secret is empty — delete it and restart the panel and "
                          f"the worker, or set {VARIABLE}")
    return text.encode()


def proof(project, subject: str, key: str) -> str:
    """`HMAC-SHA256(secret, project | subject | key)` as hex."""
    name = str(getattr(project, "name", project) or "")
    mac = hmac.new(_secret(), f"{name}|{subject}|{key}".encode(), hashlib.sha256)
    return mac.hexdigest()


@contextlib.contextmanager
def _locked(path: Path):
    try:
        with lock_beside(path).held(timeout=LOCK_SECONDS):
            yield
    except (Waited, OSError) as exc:
        raise Unavailable("the filing key store could not be locked — nothing was filed; this is "
                          "safe to repeat") from exc


def _read(path: Path) -> dict:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"version": 1, "keys": []}
    except (OSError, UnicodeError) as exc:
        raise Unavailable("the filing key store could not be read — nothing was filed; this is "
                          "safe to repeat") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise Unavailable("the filing key store could not be read — nothing was filed; this is "
                          "safe to repeat") from exc
    if (not isinstance(data, dict) or data.get("version") != 1
            or not isinstance(data.get("keys"), list)):
        raise Unavailable("the filing key store could not be read — nothing was filed; this is "
                          "safe to repeat")
    for entry in data["keys"]:
        if (not isinstance(entry, dict) or any(field not in entry for field in _FIELDS)
                or entry.get("state") not in (PENDING, SETTLED)
                or not isinstance(entry.get("at"), (int, float))):
            raise Unavailable("the filing key store could not be read — nothing was filed; this "
                              "is safe to repeat")
    return data


def _write(path: Path, data: dict) -> None:
    try:
        replace_atomically(path, json.dumps(data, ensure_ascii=False, sort_keys=True))
    except (OSError, TypeError, ValueError) as exc:
        raise Unavailable("the filing key store could not be written — nothing was filed; this is "
                          "safe to repeat") from exc


def _prune(entries: list[dict], now: float, *, keep: dict | None = None) -> list[dict]:
    return [e for e in entries if e is keep or now - float(e["at"]) < TTL_SECONDS]


def _find(entries: list[dict], subject: str, key: str) -> dict | None:
    return next((e for e in entries if e.get("subject") == subject and e.get("key") == key), None)


def _repeat(entry: dict) -> Decision:
    return Decision("repeat", card=str(entry.get("card") or ""),
                    unplaced=str(entry.get("unplaced") or ""),
                    lost=tuple(i for i in entry.get("lost") or () if isinstance(i, int)))


def _full_decision(entries: list[dict]) -> Decision:
    oldest = min(float(e["at"]) for e in entries)
    return Decision("full", expires_at=oldest + TTL_SECONDS)


def begin(project, *, subject: str, key: str, digest: str,
          now: float | None = None) -> Decision:
    """Reserve one call's key, or answer what an earlier call left under it."""
    now = _now() if now is None else float(now)
    path = store_path(project)
    with _locked(path):
        data = _read(path)
        entries = _prune(data["keys"], now)
        data["keys"] = entries
        entry = _find(entries, subject, key)
        if entry is not None:
            if entry["state"] == SETTLED:
                if str(entry.get("digest") or "") != digest:
                    return Decision("reused", card=str(entry.get("card") or ""))
                return _repeat(entry)
            if now - float(entry["at"]) <= WRITE_BOUND_SECONDS:
                return Decision("in_flight")
            original_at = float(entry["at"])
            entry["at"] = now
            _write(path, data)
            return Decision("settle", digest=str(entry.get("digest") or ""),
                            original_at=original_at, claimed_at=now)
        if len(entries) >= MAX_KEYS:
            return _full_decision(entries)
        entries.append({"key": key, "subject": subject, "digest": digest, "card": "",
                        "state": PENDING, "at": now})
        _write(path, data)
        return Decision("file")


def restore_pending(project, *, subject: str, key: str, original_at: float,
                    claimed_at: float | None = None, now: float | None = None) -> None:
    """Put a claimed pending record back at its own time when the settling read could not finish."""
    now = _now() if now is None else float(now)
    path = store_path(project)
    with _locked(path):
        data = _read(path)
        entries = data["keys"]
        entry = _find(entries, subject, key)
        if entry is None or entry["state"] != PENDING:
            return
        if claimed_at is not None and float(entry["at"]) != float(claimed_at):
            return
        entry["at"] = float(original_at)
        data["keys"] = _prune(entries, now, keep=entry)
        _write(path, data)


def settle_result(project, *, subject: str, key: str, digest: str, cards: list[str],
                  original_at: float, claimed_at: float | None = None,
                  now: float | None = None) -> Decision:
    """Settle a claimed pending record from the cards whose proof matched it."""
    now = _now() if now is None else float(now)
    found = tuple(card for card in (str(c) for c in cards) if card)
    path = store_path(project)
    with _locked(path):
        data = _read(path)
        entries = data["keys"]
        entry = _find(entries, subject, key)
        if entry is None:
            entries = _prune(entries, now)
            data["keys"] = entries
            if len(entries) >= MAX_KEYS:
                return _full_decision(entries)
            entries.append({"key": key, "subject": subject, "digest": digest, "card": "",
                            "state": PENDING, "at": now})
            _write(path, data)
            return Decision("file")
        if entry["state"] == SETTLED:
            if str(entry.get("digest") or "") != digest:
                return Decision("reused", card=str(entry.get("card") or ""))
            return _repeat(entry)
        if claimed_at is not None and float(entry["at"]) != float(claimed_at):
            return Decision("in_flight")
        if len(found) > 1:
            entry["at"] = float(original_at)
            data["keys"] = _prune(entries, now, keep=entry)
            _write(path, data)
            return Decision("ambiguous", cards=found)
        if len(found) == 1:
            card = found[0]
            earlier = str(entry.get("digest") or "")
            entry["state"] = SETTLED
            entry["card"] = card
            entry["at"] = float(original_at)
            data["keys"] = _prune(entries, now, keep=entry)
            _write(path, data)
            if digest != earlier:
                return Decision("reused", card=card)
            return Decision("repeat", card=card)
        entries = [e for e in entries if e is not entry]
        entries = _prune(entries, now)
        data["keys"] = entries
        if len(entries) >= MAX_KEYS:
            return _full_decision(entries)
        entries.append({"key": key, "subject": subject, "digest": digest, "card": "",
                        "state": PENDING, "at": now})
        _write(path, data)
        return Decision("file")


def settled(project, *, subject: str, key: str, card: str, unplaced: str = "",
            lost: tuple[int, ...] = (), now: float | None = None) -> None:
    """Record the card a keyed call filed, so a repeat answers it without touching the board."""
    now = _now() if now is None else float(now)
    path = store_path(project)
    with _locked(path):
        data = _read(path)
        entries = data["keys"]
        entry = _find(entries, subject, key)
        if entry is None or entry["state"] != PENDING:
            return
        entry["state"] = SETTLED
        entry["card"] = str(card or "")
        if unplaced:
            # a repeat answers what the first call said, and it said the card is on no column
            entry["unplaced"] = unplaced
        if lost:
            # positions among the labels the call asked for: the record holds no word of theirs
            entry["lost"] = list(lost)
        data["keys"] = _prune(entries, now, keep=entry)
        _write(path, data)


def dropped(project, *, subject: str, key: str, digest: str,
            now: float | None = None) -> None:
    """Drop the pending record of a call whose tracker write failed, so a retry files."""
    now = _now() if now is None else float(now)
    path = store_path(project)
    with _locked(path):
        data = _read(path)
        entries = data["keys"]
        entry = _find(entries, subject, key)
        if entry is None or entry["state"] != PENDING or str(entry.get("digest") or "") != digest:
            return
        data["keys"] = _prune([e for e in entries if e is not entry], now)
        _write(path, data)
