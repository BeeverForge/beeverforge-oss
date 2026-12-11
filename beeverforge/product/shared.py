"""The conversations a project shares with the product role (#1029, #1023).

A PROJECT HAS ONE ROOM — its name is its key — AND AS MANY SHARED CONVERSATIONS AS ITS PEOPLE OPEN.
A shared conversation is a ROOM IN EVERY RULE THE CORE HAS: its key, `room:<id>`, is not private
(`conversation.is_private`), so the socket hands it to whoever may read the product area
(`api/product_chat.py::may_receive`), the door does not call it direct (`door.is_direct`), the
speaker's `private` flag is False when the role answers in it (`ProductModule.answer`), and what is
asked in it reaches the room's agenda — ADR-0026 and ADR-0032: what the role says in a shared
conversation follows the room's rules, never a person's private register.

WHAT A KEY IS NOT: AN INVITATION. `room:<id>` is only a conversation when the product's registry
(`shared_conversations.json`, under the product's state, so two registry projects of one context
repository share it) holds it. A name nobody registered is refused as not found, which is also what
a person of ANOTHER product is told for an id of this one's: existence never leaks (a 404, never a
403).

SHARING A PRIVATE CONVERSATION MOVES IT. Its lines are written again under the new shared key, its
files' claims follow them, and the private lines are erased: there is never one conversation read
by one person and continued by everybody. The registry says who shared it and when — the page tells
the room — and where it came from only as `private`, never as the owner's key.

WHO MAY RENAME OR DELETE ONE: the person who opened it (or shared it) and the product's admins
(`module.may_act`). Everybody in the project may read it and write in it.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger("beeverforge.product.shared")

#: What a shared conversation's key starts with. Not a private prefix, so every rule that reads a
#: key reads it as a room.
PREFIX = "room:"
#: The shortest and longest id: letters and digits, minted here, never typed.
_ID = re.compile(r"^[a-z0-9]{6,24}$")
#: How long a write to the registry waits for its lock.
WAIT_SECONDS = 10.0


@dataclass(frozen=True)
class Shared:
    """One shared conversation: its key, its name, who opened it and when — and, when it was a
    private conversation shared, who shared it and when."""

    key: str
    name: str
    created_by: str
    created_at: str
    shared_from_private: bool = False

    @property
    def shared_by(self) -> str:
        return self.created_by if self.shared_from_private else ""

    @property
    def shared_at(self) -> str:
        return self.created_at if self.shared_from_private else ""


def is_shared_key(key: str) -> bool:
    """Whether `key` is spelled as a shared conversation's — registered or not."""
    return str(key or "").startswith(PREFIX) and bool(_ID.match(str(key)[len(PREFIX):]))


def _file(product: str) -> Path:
    from beeverforge.paths import product_state_dir

    return product_state_dir(product) / "shared_conversations.json"


def _read(product: str) -> dict[str, dict]:
    path = _file(product)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("BEEVERFORGE_SHARED_CONVERSATIONS_UNREADABLE product=%s (%s)", product, exc)
        raise
    found = data.get("shared") if isinstance(data, dict) else None
    if not isinstance(found, dict):
        return {}
    return {k: v for k, v in found.items() if isinstance(v, dict)}


def _write(product: str, found: dict[str, dict]) -> None:
    from beeverforge.util.filelock import replace_atomically

    path = _file(product)
    path.parent.mkdir(parents=True, exist_ok=True)
    replace_atomically(path, json.dumps({"shared": found}, ensure_ascii=False, sort_keys=True))


def _locked(product: str):
    from beeverforge.util.filelock import lock_beside

    path = _file(product)
    path.parent.mkdir(parents=True, exist_ok=True)
    return lock_beside(path).held(timeout=WAIT_SECONDS)


def _one(key: str, raw: dict) -> Shared:
    return Shared(key=key, name=str(raw.get("name") or ""), created_by=str(raw.get("by") or ""),
                  created_at=str(raw.get("at") or ""),
                  shared_from_private=bool(raw.get("from_private")))


def listed(product: str) -> list[Shared]:
    """Every shared conversation of the product, newest first. RAISES when the registry cannot be
    read: a list that cannot be read is not an empty one."""
    return sorted((_one(k, v) for k, v in _read(product).items()),
                  key=lambda s: s.created_at, reverse=True)


def get(product: str, key: str) -> Shared | None:
    """The registered shared conversation `key` of this product, or None — and None for a key of
    another product's, which is the 404 that does not leak. RAISES when unreadable."""
    raw = _read(product).get(str(key or ""))
    return _one(str(key), raw) if raw is not None else None


def clean_name(name: str) -> str:
    from beeverforge.product.sessions import clean_title

    return clean_title(name)


def create(product: str, *, name: str, by: str, from_private: bool = False,
           at: str = "") -> Shared:
    """Register a new shared conversation called `name` (a name is required: a shared
    conversation is found by it), opened — or shared — by `by`."""
    title = clean_name(name)
    if not title:
        raise ValueError("a shared conversation needs a name")
    with _locked(product):
        found = _read(product)
        ident = secrets.token_hex(4)
        while f"{PREFIX}{ident}" in found:
            ident = secrets.token_hex(4)
        key = f"{PREFIX}{ident}"
        found[key] = {"name": title, "by": str(by or ""),
                      "at": at or datetime.now(UTC).isoformat(), "from_private": from_private}
        _write(product, found)
    log.warning("BEEVERFORGE_SHARED_CONVERSATION_OPENED product=%s key=%s from_private=%s",
                product, key, from_private)
    return _one(key, found[key])


def rename(product: str, key: str, name: str) -> str:
    """The shared conversation's name as kept. A shared conversation always has one: clearing it is
    refused (`ValueError`), because its name is the only way to find it."""
    title = clean_name(name)
    if not title:
        raise ValueError("a shared conversation needs a name")
    with _locked(product):
        found = _read(product)
        if key not in found:
            raise KeyError(key)
        found[key] = {**found[key], "name": title}
        _write(product, found)
    return title


def forget(product: str, key: str) -> bool:
    """Take `key` out of the registry — True when it was there."""
    with _locked(product):
        found = _read(product)
        if found.pop(key, None) is None:
            return False
        _write(product, found)
    return True


def forget_product(product: str) -> int:
    """Every shared conversation of the product, forgotten with it (`project forget`)."""
    path = _file(product)
    if not path.is_file():
        return 0
    # AN UNREADABLE REGISTRY IS THE CASE THIS EXISTS FOR: `_read` logs why, and the forget goes on
    # with a count it cannot know
    try:
        count = len(_read(product))
    except Exception:  # noqa: BLE001 — the file is unlinked all the same, and the log says so
        log.warning("BEEVERFORGE_SHARED_CONVERSATIONS_FORGOTTEN_UNREAD product=%s — the registry "
                    "could not be read to count what it held; it is deleted", product)
        count = 0
    with _locked(product):
        path.unlink(missing_ok=True)
    return count


def as_data(item: Shared) -> dict:
    """What a page is told of a shared conversation — never a private key."""
    return {k: v for k, v in asdict(item).items() if k != "shared_from_private"} | {
        "thread": item.key, "shared_by": item.shared_by, "shared_at": item.shared_at,
        "was_private": item.shared_from_private}


def audience(project, key: str) -> dict:
    """WHO WILL BE ABLE TO READ the conversation `key`, in a form the page draws before a person
    writes (#1023) — never a person's name beyond the one who opened or shared a shared
    conversation, which the room is told anyway:

        audience   "project" (the room, or a shared conversation) or "owner" (private)
        readers    one plain sentence for the page's header
        kind       "room", "shared" or "private"
        name, shared_by, shared_at  for a shared one

    A registry that cannot be read says so and answers as the narrowest reading would not: it
    names no audience it could not verify (`audience` "unknown")."""
    from beeverforge.product.conversation import is_private
    from beeverforge.product.key import product_key

    name = str(getattr(project, "name", "") or "")
    if is_private(key):
        return {"audience": "owner", "kind": "private",
                "readers": "Only you can read this conversation. Nobody else in the project "
                           "sees it unless you share it."}
    if key == name or not key:
        return {"audience": "project", "kind": "room",
                "readers": "Everybody in the project can read this conversation and write in "
                           "it."}
    try:
        found = get(product_key(project), key)
    except Exception:  # noqa: BLE001 — no audience is claimed, and the log says why
        log.warning("BEEVERFORGE_SHARED_CONVERSATIONS_UNREADABLE product=%s key=%s", name, key,
                    exc_info=True)
        return {"audience": "unknown", "kind": "shared",
                "readers": "Who can read this conversation could not be checked just now."}
    if found is None:
        return {"audience": "unknown", "kind": "shared", "readers": "There is no such "
                                                                   "conversation."}
    said = ("Everybody in the project can read this conversation and write in it."
            + (f" It was shared by {found.shared_by} on {found.shared_at[:10]}."
               if found.shared_from_private else f" It was opened by {found.created_by}."))
    return {"audience": "project", "kind": "shared", "readers": said, "name": found.name,
            "shared_by": found.shared_by, "shared_at": found.shared_at}
