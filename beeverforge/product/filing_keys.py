"""A caller's filing key, and the proof a card carries of it (#1170, #1171).

A script, a chat add-on or a front end that files a defect or a ticket may send its own key with
the call. The same row, the same normalised parameters and the same caller sending the same key
again files nothing and answers the card the first call filed. One file per project under the
product's state directory records the key, the subject, the content digest, the card ref, the
state and the time — never a word the person wrote. It is written whole and atomically under its
own lock, as the product's other state files are.

A key that is in flight is refused rather than waited on. A pending record older than the row's
write bound is settled by reading the board for the card's `filing_key` proof: found, it answers
that card; not found, the record is dropped and the call files. ONE CALL THAT ONLY LOOKED CUT
OFF MAY STILL BE WRITING: a filing waits for the product's write lock, and a hosted tracker takes
its time. So the call that is about to write looks at its claim once more under that lock, and
records its card before the lock is let go (`Filing`): whoever comes next finds the card, and a
call whose key was taken over writes nothing. The proof is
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
    digest: str = ""
    original_at: float = 0.0
    claimed_at: float = 0.0
    expires_at: float = 0.0
    #: a repeat: the first call answered that its card was not placed on the board
    unplaced: bool = False
    #: `unavailable`: why, as the caller is told it
    sentence: str = ""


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
        if not path.exists():
            token = secrets.token_hex(32)
            path.parent.mkdir(parents=True, exist_ok=True)
            # written whole, so nobody reads it empty, and once: whoever comes second keeps it
            with lock_beside(path).held(timeout=LOCK_SECONDS):
                if not path.exists():
                    replace_atomically(path, token)
        text = path.read_text(encoding="utf-8").strip()
    except (Waited, OSError) as exc:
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


def _answered(entry: dict, digest: str) -> Decision:
    """What a key that filed its card answers: that card, or that it filed something else."""
    card = str(entry.get("card") or "")
    if str(entry.get("digest") or "") != digest:
        return Decision("reused", card=card)
    return Decision("repeat", card=card, unplaced=bool(entry.get("unplaced")))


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
                return _answered(entry, digest)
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
        return Decision("file", claimed_at=now)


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
            return Decision("file", claimed_at=now)
        if entry["state"] == SETTLED:
            return _answered(entry, digest)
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
        return Decision("file", claimed_at=now)


def take(project, *, subject: str, key: str, digest: str, claimed_at: float,
         now: float | None = None) -> Decision:
    """The claim looked at once more, by the call about to write, under the product's write lock:
    `file` when it is still this call's, with its time moved to now, so that the write bound is of
    the tracker's write and not of the wait before it. Else what the key answers by now."""
    now = _now() if now is None else float(now)
    path = store_path(project)
    with _locked(path):
        data = _read(path)
        entry = _find(data["keys"], subject, key)
        if entry is None:
            entry = {"key": key, "subject": subject, "digest": digest, "card": "",
                     "state": PENDING, "at": now}
            data["keys"].append(entry)
        elif entry["state"] == SETTLED:
            return _answered(entry, digest)
        elif float(entry["at"]) != float(claimed_at):
            return Decision("in_flight")
        entry["at"] = now
        data["keys"] = _prune(data["keys"], now, keep=entry)
        _write(path, data)
        return Decision("file", claimed_at=now)


def settled(project, *, subject: str, key: str, digest: str, card: str, unplaced: bool = False,
            now: float | None = None) -> None:
    """Record the card a keyed call filed, so a repeat answers it without touching the board.

    THE CARD EXISTS, so it is recorded whoever holds the pending record by now: a call that took
    the key over while this one was still writing finds this card under it."""
    now = _now() if now is None else float(now)
    path = store_path(project)
    with _locked(path):
        data = _read(path)
        entries = data["keys"]
        entry = _find(entries, subject, key)
        if entry is None:
            entry = {"key": key, "subject": subject, "at": now, "state": PENDING, "card": ""}
            entries.append(entry)
        if entry["state"] == SETTLED and entry["card"] != str(card or ""):
            return
        entry.update(state=SETTLED, card=str(card or ""), digest=digest)
        if unplaced:
            entry["unplaced"] = True
        data["keys"] = _prune(entries, now, keep=entry)
        _write(path, data)


def dropped(project, *, subject: str, key: str, claimed_at: float,
            now: float | None = None) -> None:
    """Drop the pending record of a call that wrote nothing, so a retry files."""
    _not_filed(project, subject=subject, key=key, claimed_at=claimed_at, now=now, keep=False)


def unsure(project, *, subject: str, key: str, claimed_at: float,
           now: float | None = None) -> None:
    """Leave the pending record of a call whose tracker write FAILED as one past its bound: a write
    that timed out may have made the card, so the next call with the key reads the board first, at
    once, and files when the card is not there."""
    _not_filed(project, subject=subject, key=key, claimed_at=claimed_at, now=now, keep=True)


def _not_filed(project, *, subject: str, key: str, claimed_at: float, now: float | None,
               keep: bool) -> None:
    now = _now() if now is None else float(now)
    path = store_path(project)
    with _locked(path):
        data = _read(path)
        entries = data["keys"]
        entry = _find(entries, subject, key)
        if (entry is None or entry["state"] != PENDING
                or float(entry["at"]) != float(claimed_at)):
            return
        if keep:
            entry["at"] = now - WRITE_BOUND_SECONDS - 1
        else:
            entries = [e for e in entries if e is not entry]
        data["keys"] = _prune(entries, now, keep=entry if keep else None)
        _write(path, data)


@dataclass
class Filing:
    """One keyed call that may file, handed to the pen that writes the card
    (`ProductModule.file_ticket`, `file_defect`). The pen asks `may_write` and says `wrote` inside
    the product's write lock, so between the two no other call of the product writes a card."""

    project: object
    subject: str
    key: str
    digest: str
    proof: str
    claimed_at: float
    #: what the key answered when the pen asked: `file`, or why nothing was written
    decision: Decision | None = None
    card: str = ""

    def may_write(self) -> bool:
        try:
            self.decision = take(self.project, subject=self.subject, key=self.key,
                                 digest=self.digest, claimed_at=self.claimed_at)
        except Unavailable as exc:
            self.decision = Decision("unavailable", sentence=exc.sentence)
        if self.decision.kind != "file":
            return False
        self.claimed_at = self.decision.claimed_at
        return True

    def wrote(self, card: str, *, unplaced: bool = False) -> None:
        """Never raises: the card exists, and a retry finds it by its proof."""
        self.card = str(card or "")
        try:
            settled(self.project, subject=self.subject, key=self.key, digest=self.digest,
                    card=self.card, unplaced=unplaced)
        except Unavailable as exc:
            log.error("BEEVERFORGE_FILING_KEY_NOT_SETTLED project=%s (%s) — the card was filed; "
                      "a retry finds it by its proof after the write bound",
                      getattr(self.project, "name", "?"), exc.sentence)

    def failed(self) -> None:
        """The call ended with no card. Whether the tracker was asked for one decides if the next
        call looks for it first. A record another call holds by now is left alone."""
        if self.card or (self.decision is not None and self.decision.kind != "file"):
            return
        forget = unsure if self.decision is not None else dropped
        try:
            forget(self.project, subject=self.subject, key=self.key, claimed_at=self.claimed_at)
        except Unavailable as exc:
            log.warning("could not update the pending filing key after a failed write: %s",
                        exc.sentence)
