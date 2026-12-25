"""What a person says rests sealed, under a key of its conversation (ADR-0070).

ONE MODULE, AND IT KNOWS NO STORE. A caller says WHOSE (the product and the conversation) and WHERE
(the name of the place); what comes back is a text that says nothing to whoever reads the disk. Both
are bound to the ciphertext, so a line moved to another conversation, or to another place, does not
open.

TWO LAYERS OF KEYS. Each conversation has a key of its own, made at its first seal and kept wrapped
by the installation's key, in a folder of its own: `forget` deletes that one small file and every
copy of what it sealed is unreadable, wherever it lies. The installation's key comes from a vault
secret, else the credential store, else a file the factory makes. A source that is configured and
does not answer is never replaced by the next one, and neither is a key that is not the one the
conversation keys here are wrapped under: writing under a second key would split the installation's
text in two. The one move that happens by itself is from the factory's own file to a key the
operator names, which is what the factory asks them to do.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from beeverforge.util.filelock import lock_beside

log = logging.getLogger("beeverforge.memory.sealed")

#: The switch: sealing is on unless this says `off`. Reading opens both forms whatever it says.
SWITCH_ENV = "BEEVERFORGE_SEAL"
#: The whole address of the vault secret that holds the installation's key.
VAULT_ENV = "BEEVERFORGE_SEAL_VAULT_URL"
#: The one name the installation's key is asked of the credential store under.
SECRET_NAME = "BEEVERFORGE_SEAL_KEY"
#: Another folder for the keys, instead of `keys/` beside the registry.
KEYS_ENV = "BEEVERFORGE_KEYS_DIR"

VAULT, STORE, FACTORY = "vault", "secret store", "factory"

#: What a sealed text begins with, and a sealed file.
PREFIX = "bf1:"
MAGIC = b"bf1:\x00"
_SEALED = re.compile(r"bf1:[A-Za-z0-9+/]{38,}={0,2}")

#: With sealing off, what would be read as sealed (or as this) is written behind it, so that what
#: was written is what is read. The control character keeps it apart from anything a person types.
ESCAPE = "bf0:\x1f"
ESCAPE_BYTES = b"bf0:\x00"

#: WHAT WAS SEALED SAYS SO, after its nonce: a stamp made from the nonce itself. A text written
#: before there was sealing may have the shape of a sealed one, and its shape alone would make it a
#: line whose key is gone, which is a line that is no longer there. The stamp is no secret and
#: proves nothing to an enemy; it tells a sealed value from a text without asking for a key. IT
#: DOES NOT NAME THE KEYS FOLDER: a folder that is lost, or left out of a restored backup, would
#: turn every sealed line into a text, and people and the model would be handed the cipher.
_STAMP = 8
#: The bytes a sealed value holds beyond what it seals: its nonce, the stamp and the cipher's tag.
OVERHEAD = 12 + _STAMP + 16

#: A secret shorter than this is a placeholder somebody forgot, not a key.
MIN_SECRET = 16

#: Seconds a vault that did not answer is not asked again: a conversation is thousands of rows.
_RETRY_SECONDS = 15

#: The vault's key, by address: read once per process. And the last failure, by address.
_HELD: dict[str, bytes] = {}
_FAILED: dict[str, tuple[float, str]] = {}


class SealError(RuntimeError):
    """Text could not be sealed or opened."""


class Unopenable(SealError):
    """A sealed value that will not open here: its key is gone, or it was moved. To a reader it is
    a line that is no longer there."""


class NoInstallationKey(SealError):
    """The installation's key cannot be had. Never answered by using another one."""


@dataclass(frozen=True)
class State:
    """What a start-up line and the doctor say. No key in it."""

    on: bool
    source: str = ""
    where: str = ""
    problem: str = ""
    #: False only for the factory's own key before the first start made it
    made: bool = True
    #: which installation key, and which keys folder: what two processes are compared by
    key_id: str = ""
    folder_id: str = ""


def sealing_on() -> bool:
    return (os.environ.get(SWITCH_ENV) or "").strip().lower() != "off"


def keys_dir() -> Path:
    named = (os.environ.get(KEYS_ENV) or "").strip()
    if named:
        return Path(named).expanduser()
    from beeverforge.registry import ProjectRegistry

    return ProjectRegistry().path.parent / "keys"


# ── sealing ─────────────────────────────────────────────────────────────────────────────────────

def is_sealed(value) -> bool:
    if isinstance(value, str):
        return value.startswith(PREFIX) and _SEALED.fullmatch(value) is not None
    return isinstance(value, bytes) and value.startswith(MAGIC)


def is_marked(value) -> bool:
    """Whether what is stored is not what was written: sealed, or behind the escape."""
    escape = ESCAPE if isinstance(value, str) else ESCAPE_BYTES
    return is_sealed(value) or (isinstance(value, (str, bytes)) and value.startswith(escape))


def seal(project, conversation: str, text: str, *, place: str, make: bool = True) -> str:
    """`text` sealed for this conversation and this place. With sealing off, or nothing to seal,
    it is stored as it is, behind the escape when it would not be read back as written. Without
    `make` only a key that exists seals, and `Unopenable` says there is none."""
    if not text:
        return text
    if not sealing_on():
        return ESCAPE + text if is_marked(text) else text
    sealed = _encrypt(project, conversation, text.encode("utf-8", "surrogatepass"), place, make)
    return PREFIX + base64.b64encode(sealed).decode("ascii")


def unseal(project, conversation: str, value, *, place: str):
    """The text of a sealed `value`; anything else as it is, so what was written before is
    read by the same code, whatever its shape. RAISES `Unopenable` when its key is gone."""
    return Opener(project, conversation).text(value, place=place)


def seal_bytes(project, conversation: str, data: bytes, *, place: str,
               make: bool = True) -> bytes:
    if not sealing_on():
        return ESCAPE_BYTES + data if is_marked(data) else data
    return MAGIC + _encrypt(project, conversation, data, place, make)


def key_ready(project, conversation: str) -> bool:
    """The conversation's key, made now if it has none, so that what is sealed later can ask for
    it without making one. False when it cannot be had just now, or sealing is off."""
    if not sealing_on():
        return False
    try:
        _conversation_key(_scope(project), str(conversation), make=True)
    except (SealError, OSError) as exc:
        log.warning("BEEVERFORGE_SEAL_KEY_NOT_READY (%s)", str(exc)[:160])
        return False
    return True


def unseal_bytes(project, conversation: str, data: bytes, *, place: str) -> bytes:
    return Opener(project, conversation).bytes(data, place=place)


class Opener:
    """One conversation's reader: its key is looked for once, however many lines it opens."""

    def __init__(self, project, conversation: str) -> None:
        self.scope, self.conversation = _scope(project), str(conversation)
        self._key: bytes | None = None

    def text(self, value, *, place: str):
        """What `value` says. A value that was not sealed is returned as it is, the very
        object: what was written before there was sealing, whatever its shape."""
        if not isinstance(value, str):
            return value
        if value.startswith(ESCAPE):
            return value[len(ESCAPE):]
        if not is_sealed(value):
            return value
        try:
            raw = base64.b64decode(value[len(PREFIX):], validate=True)
        except ValueError:
            return value    # nothing sealed is written like this
        opened = self._open(raw, place)
        return value if opened is None else opened.decode("utf-8", "surrogatepass")

    def bytes(self, data: bytes, *, place: str) -> bytes:
        if data.startswith(ESCAPE_BYTES):
            return data[len(ESCAPE_BYTES):]
        if not is_sealed(data):
            return data
        opened = self._open(data[len(MAGIC):], place)
        return data if opened is None else opened

    def _open(self, raw: bytes, place: str) -> bytes | None:
        """What `raw` holds, or None when it was not sealed."""
        nonce, stamp, body = raw[:12], raw[12:12 + _STAMP], raw[12 + _STAMP:]
        if stamp != _stamp(nonce):
            return self._before_the_stamp(raw, place)
        if self._key is None:
            self._key = _conversation_key(self.scope, self.conversation, make=False)
        try:
            return AESGCM(self._key).decrypt(nonce, body,
                                             _aad(self.scope, self.conversation, place))
        except (InvalidTag, ValueError):
            raise Unopenable(f"a sealed value does not open as `{place}` of this "
                             f"conversation") from None

    def _before_the_stamp(self, raw: bytes, place: str) -> bytes | None:
        """What `raw` holds when the first sealing wrote it, which had no stamp, or None when it
        was not sealed. ONLY THIS CONVERSATION'S KEY SAYS WHICH: a value it opens was sealed, and
        every other one is a text of that shape, kept as it was written."""
        try:
            if self._key is None:
                self._key = _conversation_key(self.scope, self.conversation, make=False)
            return AESGCM(self._key).decrypt(raw[:12], raw[12:],
                                             _aad(self.scope, self.conversation, place))
        except (Unopenable, InvalidTag, ValueError):
            return None


def _encrypt(project, conversation: str, data: bytes, place: str, make: bool) -> bytes:
    scope = _scope(project)
    if not conversation:
        raise SealError("nothing is sealed without a conversation to seal it for")
    key = _conversation_key(scope, str(conversation), make=make)
    nonce = os.urandom(12)
    return (nonce + _stamp(nonce)
            + AESGCM(key).encrypt(nonce, data, _aad(scope, str(conversation), place)))


def _stamp(nonce: bytes) -> bytes:
    """What says a value was sealed, and is not a text of the same shape."""
    return hashlib.sha256(b"beeverforge bf1 sealed\0" + nonce).digest()[:_STAMP]


def _aad(scope: str, conversation: str, place: str) -> bytes:
    return "\0".join(("bf1", scope, conversation, place)).encode("utf-8", "surrogatepass")


def _scope(project) -> str:
    """The product a key belongs to: a partition's name as it is, else the project's product."""
    if isinstance(project, str):
        return project
    from beeverforge.product.key import product_key

    try:
        return product_key(project)
    except AttributeError:
        return f"project:{getattr(project, 'name', '') or ''}"


# ── the keys of the conversations ───────────────────────────────────────────────────────────────

def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:32]


def key_folder(project) -> Path:
    """Where one product's conversation keys rest."""
    return keys_dir() / "conversations" / _digest(_scope(project))


def _key_path(scope: str, conversation: str) -> Path:
    return keys_dir() / "conversations" / _digest(scope) / f"{_digest(conversation)}.key"


def _wrap_aad(path: Path) -> bytes:
    # the path's own two digests: what a move to another key can rebuild without any store
    return f"bf1 key\0{path.parent.name}\0{path.stem}".encode("ascii")


def _wrap(installation: bytes, key: bytes, path: Path) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(installation).encrypt(nonce, key, _wrap_aad(path))


def _unwrap(installation: bytes, wrapped: bytes, path: Path) -> bytes:
    return AESGCM(installation).decrypt(wrapped[:12], wrapped[12:], _wrap_aad(path))


def _conversation_key(scope: str, conversation: str, *, make: bool) -> bytes:
    path = _key_path(scope, conversation)
    # a deleted conversation is answered without asking for the installation's key
    if not make and not path.exists():
        raise Unopenable("the key of this conversation is gone")
    installation = _installation(make=make)
    if installation is None:
        raise Unopenable("the key of this conversation is gone")
    if not path.exists():
        # the worker and the panel may both be here: one makes it, both read what is there
        with _locked():
            if not path.exists():
                if _mark() != _print(installation):
                    raise NoInstallationKey("the installation's key changed while a "
                                            "conversation's key was made")
                _write(path, _wrap(installation, AESGCM.generate_key(256), path))
    try:
        return _unwrap(installation, path.read_bytes(), path)
    except FileNotFoundError:
        raise Unopenable("the key of this conversation is gone") from None
    except (InvalidTag, ValueError):
        raise Unopenable("the key of this conversation is damaged") from None


def forget(project, conversation: str) -> bool:
    """Delete a conversation's key: what it sealed opens nowhere again."""
    path = _key_path(_scope(project), str(conversation))
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


def forget_all(project) -> int:
    """Every conversation key of a product, for a project that is forgotten."""
    folder = key_folder(project)
    if not folder.is_dir():
        return 0
    count = len(list(folder.glob("*.key")))
    shutil.rmtree(folder)
    return count


# ── the installation's key ──────────────────────────────────────────────────────────────────────

def derived(use: bytes, *, make: bool = True) -> bytes:
    """A key of 32 bytes for another use, from the installation's. With `make` False, a process
    that only reads never makes a key of its own to read with."""
    installation = _installation(make=make)
    if installation is None:
        raise NoInstallationKey(f"there is no installation key in {keys_dir()}: this process "
                                f"does not read what another one sealed")
    return _derive(installation, use)


def derived_before(use: bytes) -> list[bytes]:
    """The same use's keys under the installation keys this one replaced (`_move`): what was
    sealed with a derived key before the move still opens."""
    installation = _installation(make=False)
    out = []
    for path in sorted((keys_dir() / "former").glob("*.key")):
        try:
            out.append(_derive(_unwrap(installation, path.read_bytes(), path), use))
        except (InvalidTag, ValueError, TypeError):
            log.warning("BEEVERFORGE_SEAL_KEY_DAMAGED %s does not open", path)
    return out


def _derive(installation: bytes, use: bytes) -> bytes:
    return _hkdf(installation, b"beeverforge bf1 derived\0" + use)


def _hkdf(material: bytes, info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(material)


def _stretched(secret: str, what: str) -> bytes:
    secret = secret.strip()
    if len(secret) < MIN_SECRET:
        raise NoInstallationKey(f"{what} holds fewer than {MIN_SECRET} characters: it is not "
                                f"taken as the installation's key")
    return _hkdf(secret.encode("utf-8"), b"beeverforge bf1 installation")


def _print(key: bytes) -> str:
    """Which key this is, said without saying it."""
    return hmac.new(key, b"beeverforge bf1 which key", hashlib.sha256).hexdigest()


def _own_file() -> Path:
    return keys_dir() / "installation.key"


def _own_key() -> bytes | None:
    path = _own_file()
    try:
        text = path.read_text(encoding="ascii")
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise NoInstallationKey(f"{path} cannot be read ({type(exc).__name__})") from None
    return _stretched(text, str(path))


def _mark() -> str:
    """The key the conversation keys here are wrapped under, "" before there is one."""
    try:
        return (keys_dir() / "installation.id").read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return ""


def _folder_id(*, make: bool = False) -> str:
    """Which keys folder this is. Two processes can hold one named key and still not share the
    folder where the conversations' keys are."""
    path = keys_dir() / "folder.id"
    if make and not path.exists():
        with _locked():
            if not path.exists():
                _write(path, secrets.token_hex(4).encode("ascii"))
    try:
        return path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return ""


def _from_source() -> tuple[str, bytes | None, str]:
    """`(source, key, where)`. The key is None only for the factory's own before it is made."""
    url = (os.environ.get(VAULT_ENV) or "").strip()
    if url:
        return VAULT, _from_vault(url), url
    from beeverforge.adapters.credential_store import registry as credential_store

    found = credential_store.lookup(SECRET_NAME, quiet=True)
    if found.refused:
        raise NoInstallationKey(f"the credential store does not give {SECRET_NAME}: "
                                f"{found.refused}")
    if found.value:
        return STORE, _stretched(found.value, found.reference), found.reference
    return FACTORY, _own_key(), str(_own_file())


def _lost() -> NoInstallationKey:
    return NoInstallationKey(f"the conversation keys in {keys_dir()} are wrapped under another "
                             f"key than the one configured here: name the vault secret "
                             f"({VAULT_ENV}) or the {SECRET_NAME} that wrapped them, or put "
                             f"installation.key back")


def _installation(*, make: bool) -> bytes | None:
    """The installation's key, checked against the one the conversation keys are wrapped under.
    None only when the factory's own was never made and `make` is False."""
    source, key, _where = _from_source()
    if key is None:
        if not make and not _mark():
            return None
        # asked again under the lock: another process may be making it right now
        with _locked():
            if not _own_file().exists():
                if _mark():
                    raise _lost()
                _write(_own_file(), secrets.token_hex(32).encode("ascii"))
                log.warning("BEEVERFORGE_SEAL_KEY_MADE the factory made the installation's key "
                            "(%s)", _own_file())
        key = _own_key()
    if _mark() == _print(key) and (source == FACTORY or not _own_file().exists()):
        return key
    with _locked():
        mark = _mark()
        own = None if source == FACTORY else _own_key()
        if mark and mark != _print(key):
            if own is None or _print(own) != mark:
                raise _lost()
            _move(own, key)
        _write(keys_dir() / "installation.id", _print(key).encode("ascii"))
        if own is not None:
            _own_file().unlink(missing_ok=True)
    return key


def _move(old: bytes, new: bytes) -> None:
    """Every conversation key wrapped again, from the factory's own key to the one now named.
    Interrupted, it is taken up again: a key already moved is left as it is."""
    moved = 0
    # kept, wrapped by the new one, for what was sealed with a key derived from it
    former = keys_dir() / "former" / f"{_print(old)[:16]}.key"
    _write(former, _wrap(new, old, former))
    for path in sorted((keys_dir() / "conversations").glob("*/*.key")):
        wrapped = path.read_bytes()
        try:
            _unwrap(new, wrapped, path)
            continue
        except (InvalidTag, ValueError):
            pass
        try:
            _write(path, _wrap(new, _unwrap(old, wrapped, path), path))
            moved += 1
        except (InvalidTag, ValueError):
            log.warning("BEEVERFORGE_SEAL_KEY_DAMAGED %s opens with neither key", path)
    log.warning("BEEVERFORGE_SEAL_KEY_MOVED %d conversation keys are now wrapped under the "
                "configured key; the factory's own file is removed", moved)


def _folder(path: Path) -> None:
    """`path` and its parents up to the keys folder, this user's alone."""
    root = keys_dir()
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    for one in (path, *path.parents):
        os.chmod(one, 0o700)
        if one == root:
            break


def _write(path: Path, data: bytes) -> None:
    _folder(path.parent)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".writing-")  # 0600 from the start
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _locked():
    _folder(keys_dir())
    return lock_beside(keys_dir() / "installation.id").held(timeout=30.0)


# ── the vault ───────────────────────────────────────────────────────────────────────────────────

def _from_vault(url: str) -> bytes:
    if held := _HELD.get(url):
        return held
    when, said = _FAILED.get(url, (0.0, ""))
    if time.time() < when + _RETRY_SECONDS:
        raise NoInstallationKey(said)
    try:
        key = _stretched(_vault_secret(url), "the vault secret")
    except NoInstallationKey as exc:
        _FAILED[url] = (time.time(), str(exc))
        raise
    _HELD[url] = key
    return key


def _vault_secret(url: str) -> str:
    from beeverforge.adapters.credential import vault

    try:
        return vault.secret(url)
    except vault.NoSecret as exc:
        raise NoInstallationKey(f"the vault secret named by {VAULT_ENV} cannot be had: "
                                f"{exc}") from None


# ── said to whoever runs it ─────────────────────────────────────────────────────────────────────

def state() -> State:
    """Where the installation's key comes from and whether it answers. Makes and moves nothing."""
    on = sealing_on()
    try:
        source, key, where = _from_source()
        mark = _mark()
        if key is None:
            # the mark is written after the file, so a mark with no key is read once more
            key = _own_key() if mark else None
            if key is None:
                if mark:
                    raise _lost()
                return State(on=on, source=source, where=where, made=False)
        if mark and mark != _print(key):
            own = None if source == FACTORY else _own_key()
            if own is None or _print(own) != mark:
                raise _lost()
        return State(on=on, source=source, where=where, key_id=_print(key)[:8],
                     folder_id=_folder_id())
    except (SealError, OSError) as exc:
        return State(on=on, problem=str(exc))


def said() -> tuple[int, str]:
    """`(log level, sentence)` for the state as it is."""
    now = state()
    switch = "on" if now.on else f"OFF ({SWITCH_ENV}=off): conversations are written readable"
    if now.problem:
        return logging.ERROR, (f"sealing is {switch}; the installation's key cannot be had and "
                               f"no other is used in its place: {now.problem}")
    ids = ""
    if now.key_id:
        folder = f", keys folder id {now.folder_id}" if now.folder_id else ""
        ids = f" [key id {now.key_id}{folder}: the worker and the panel must show the same]"
    if now.source == VAULT:
        return logging.INFO, f"sealing is {switch}; the installation's key is a vault secret{ids}"
    if now.source == STORE:
        return logging.INFO, (f"sealing is {switch}; the installation's key comes from the "
                              f"credential store ({now.where}){ids}")
    if not now.on:
        return logging.INFO, f"sealing is {switch}{ids}"
    made = "the factory made the installation's key itself" if now.made else \
        "no key is configured, and the factory makes one at its first start"
    return logging.WARNING, (f"sealing is {switch}; {made} ({now.where}): it rests on the same "
                             f"disk as what it seals: name a vault ({VAULT_ENV}) or a secret "
                             f"({SECRET_NAME}){ids}")


def say_at_start(logger: logging.Logger) -> None:
    """The start-up line, with the key made or moved now if it is due. Never raises."""
    try:
        if sealing_on():
            try:
                _installation(make=True)
                _folder_id(make=True)
            except (SealError, OSError):
                pass  # said below, by name
        level, sentence = said()
        logger.log(level, "BEEVERFORGE_SEALING %s", sentence)
        from beeverforge.roles import at_rest

        at_rest.at_start(logger)
    except Exception:  # noqa: BLE001 — a process starts and says what it could not
        logger.error("BEEVERFORGE_SEALING could not be checked", exc_info=True)
