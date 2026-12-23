"""The DEPLOYMENT's own gates and protected paths, applied from outside the package (ADR-0058 D1).

The policy floor had two homes, both inside the installed wheel:
`policy/floor.py` and `org_defaults/floor.yaml`. A deployment that needed one more gate or one
more protected path had to edit the package, and a reinstall or image rebuild overwrote it. This
is the operator-provided layer, merged between the shipped floor and the project, that may only
tighten what the floor already requires.

WHO MAY SET IT. `BEEVERFORGE_GATE_OVERLAY` (and its kind, `BEEVERFORGE_GATE_OVERLAY_KIND`) is
read from the process environment and nowhere else — never from a project's manifest, never from
an add-on. The environment belongs to whoever runs the stack, the same supply-chain rule
`BEEVERFORGE_GUIDELINES_DIR` follows.

TWO KINDS, BORN WITH TWO. `dir` names a read-only mounted directory holding `gates.yaml`, checked
for group/other write bits and for a file that links out of it, and stamped with the file's
SHA-256 and its checkout commit when it has one. `bundle` names a `.tar.gz` reference pinned as
`<reference>#sha256=<64 hex>`; the digest is required, verified before anything is read, unpacked
without links or paths that leave the temporary directory, and cached by that digest so a later
process can use it after the original is gone.

TIGHTEN ONLY. The overlay carries `validate:` gates and `protected_paths:` and nothing else. A new
gate is added under the reserved `deployment.<role>` name; a shipped baseline role may only be
promoted from advisory to blocking with `advisory: false`. Replacing a baseline command or
timeout, dropping `advisory`, or adding a baseline role (`test`) is refused, and so is any key
outside the two lists. Protected paths are a union, so no entry can drop a shipped path.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import logging
import os
import re
import shutil
import tarfile
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any

from yaml import YAMLError

from beeverforge import environ
from beeverforge.contracts.manifest import DEPLOYMENT_ROLE_PREFIX
from beeverforge.util import yaml_io

log = logging.getLogger("beeverforge.policy.gate_overlay")

ENV_VAR = "BEEVERFORGE_GATE_OVERLAY"
KIND_VAR = "BEEVERFORGE_GATE_OVERLAY_KIND"
FILE = "gates.yaml"
DIR = "dir"
BUNDLE = "bundle"
PREFIX = DEPLOYMENT_ROLE_PREFIX

APPLIED = "BEEVERFORGE_GATE_OVERLAY_APPLIED"
LOOSENS = "BEEVERFORGE_GATE_OVERLAY_LOOSENS"
OUT_OF_SCOPE = "BEEVERFORGE_GATE_OVERLAY_OUT_OF_SCOPE"
UNREADABLE = "BEEVERFORGE_GATE_OVERLAY_UNREADABLE"
WRITABLE = "BEEVERFORGE_GATE_OVERLAY_WRITABLE"
UNVERIFIED = "BEEVERFORGE_GATE_OVERLAY_UNVERIFIED"

_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
_MAX_BUNDLE_BYTES = 64 * 1024 * 1024
_MAX_MEMBER_BYTES = 16 * 1024 * 1024
_WRITE_BITS = 0o022

_REMEDY = {
    UNREADABLE: (
        f"check the path and permissions the message names, or unset {ENV_VAR}; "
        f"`beeverforge doctor` shows the same line"),
    WRITABLE: (
        f"run `chmod go-w` on the path the message names so group and other cannot write it, "
        f"or unset {ENV_VAR}"),
    UNVERIFIED: (
        f"pin the bundle's SHA-256 in {ENV_VAR} as <reference>#sha256=<64 hex>, or unset "
        f"{ENV_VAR}"),
    LOOSENS: (
        f"remove the entry from the overlay: it may only add gates or protected paths, or "
        f"promote an advisory baseline gate to blocking with `advisory: false`, or unset "
        f"{ENV_VAR}"),
    OUT_OF_SCOPE: (
        f"keep only `validate:` and `protected_paths:` in the overlay, with new gates carrying "
        f"`command` (and optionally `advisory` and `timeout_minutes`), or unset {ENV_VAR}"),
}


class _Refused(Exception):
    def __init__(self, code: str, text: str, remedy: str = "") -> None:
        super().__init__(text)
        self.code = code
        self.text = text
        self.remedy = remedy


@dataclass(frozen=True)
class Stamp:
    kind: str = ""
    reference: str = ""
    sha256: str = ""
    version: str = ""
    commit: str = ""

    def describe(self) -> str:
        parts = [f"{self.kind} {self.reference}", f"sha256={self.sha256}"]
        if self.version:
            parts.append(f"version={self.version}")
        if self.commit:
            parts.append(f"commit={self.commit}")
        return " ".join(parts)


@dataclass(frozen=True)
class LoadedOverlay:
    stamp: Stamp
    gates: dict[str, dict[str, Any]]
    protected_paths: tuple[str, ...] = ()


@dataclass(frozen=True)
class OverlayState:
    status: str = "unset"
    overlay: LoadedOverlay | None = None
    code: str = ""
    message: str = ""
    remedy: str = ""


@dataclass(frozen=True)
class _Source:
    document: object
    stamp: Stamp


def _parse_document(text: str | bytes) -> object:
    """Read one overlay YAML document through the bounded core loader."""
    return yaml_io.load(text)


def _redact_reference(reference: str) -> str:
    if "://" not in reference:
        return reference
    parts = urllib.parse.urlsplit(reference)
    if "@" not in parts.netloc:
        return reference
    host = parts.netloc.rsplit("@", 1)[1]
    return urllib.parse.urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))


def _refuse_writable(path: Path) -> None:
    mode = path.stat().st_mode
    if mode & _WRITE_BITS:
        raise _Refused(
            WRITABLE,
            f"{path} is writable by group or other (mode {oct(mode & 0o777)}): the gate overlay "
            f"must be read-only to the deployment; run `chmod go-w {path}`")


def _git_marker(root: Path) -> str:
    from beeverforge.orchestrator.operator_guidelines import _git_version

    return _git_version(root) or ""


def _load_dir(reference: str) -> _Source:
    root = Path(reference).expanduser()
    try:
        resolved = root.resolve(strict=True)
    except OSError as exc:
        raise _Refused(UNREADABLE, f"{root} could not be resolved ({exc})") from exc
    if not resolved.is_dir():
        raise _Refused(UNREADABLE, f"{root} is not a directory")
    _refuse_writable(resolved)
    gates_path = resolved / FILE
    try:
        candidate = gates_path.resolve(strict=True)
    except OSError as exc:
        raise _Refused(UNREADABLE, f"{gates_path} could not be read ({exc})") from exc
    if candidate == resolved or not candidate.is_relative_to(resolved):
        raise _Refused(
            UNREADABLE,
            f"{gates_path} resolves to {candidate}, outside the gate overlay directory "
            f"{resolved} — a link out of the overlay is refused")
    if not candidate.is_file():
        raise _Refused(UNREADABLE, f"{gates_path} is not a file")
    _refuse_writable(candidate)
    try:
        if candidate.stat().st_size > yaml_io.MAX_BYTES:
            raise _Refused(UNREADABLE, f"{gates_path} is over the {yaml_io.MAX_BYTES:,}-byte "
                                      f"ceiling a gate overlay is read to")
        data = candidate.read_bytes()
    except _Refused:
        raise
    except OSError as exc:
        raise _Refused(UNREADABLE, f"{gates_path} could not be read ({exc})") from exc
    try:
        document = _parse_document(data)
    except (YAMLError, ValueError) as exc:
        raise _Refused(UNREADABLE, f"{gates_path} is not valid YAML: {exc}") from exc
    stamp = Stamp(kind=DIR, reference=_redact_reference(reference),
                  sha256=hashlib.sha256(data).hexdigest(), commit=_git_marker(resolved))
    return _Source(document=document, stamp=stamp)


def _others_entry(path: Path) -> bool:
    """Whether somebody else owns `path`: its owner can write inside it whatever its mode says."""
    geteuid = getattr(os, "geteuid", None)
    return geteuid is not None and path.lstat().st_uid != geteuid()


def _refuse_others(path: Path) -> None:
    if _others_entry(path):
        raise _Refused(
            UNVERIFIED,
            f"{path} is owned by another user: the gate overlay bundle cache must be the "
            f"deployment's own", f"remove {path}, or unset {ENV_VAR}")


def _cache_root() -> Path:
    root = Path(tempfile.gettempdir()) / "beeverforge-gate-overlay"
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise _Refused(
            UNREADABLE,
            f"the gate overlay bundle cache at {root} is not a plain directory; remove it so a "
            f"private cache can be created")
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        mode = root.stat().st_mode
        _refuse_others(root)
    except OSError as exc:
        raise _Refused(
            UNREADABLE,
            f"the gate overlay bundle cache at {root} could not be created ({exc})") from exc
    if mode & _WRITE_BITS:
        raise _Refused(
            WRITABLE,
            f"{root} is writable by group or other (mode {oct(mode & 0o777)}): the gate overlay "
            f"bundle cache must not be; run `chmod go-w {root}`")
    return root


def _reference_parts(reference: str) -> tuple[str, str]:
    source, sep, digest = reference.rpartition("#sha256=")
    if not sep or not source or not _SHA256.match(digest):
        raise _Refused(
            UNVERIFIED,
            f"{_redact_reference(reference)!r} does not pin a SHA-256 — a bundle reference is "
            f"<reference>#sha256=<64 hex>")
    return source, digest.lower()


def _bundle_bytes(source: str) -> bytes:
    if source.startswith(("http://", "https://")):
        try:
            request = urllib.request.Request(source, headers={"User-Agent": "beeverforge"})
            with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
                data = response.read(_MAX_BUNDLE_BYTES + 1)
        except Exception as exc:  # noqa: BLE001 — every fetch failure is one unreadable bundle
            raise _Refused(
                UNREADABLE,
                f"the gate overlay bundle {_redact_reference(source)!r} could not be fetched "
                f"({str(exc)[:160]})") from exc
    else:
        path = Path(source).expanduser()
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise _Refused(UNREADABLE,
                           f"the gate overlay bundle {path} could not be read ({exc})") from exc
    if len(data) > _MAX_BUNDLE_BYTES:
        raise _Refused(UNREADABLE,
                       f"the gate overlay bundle is over the {_MAX_BUNDLE_BYTES:,}-byte ceiling")
    return data


def _safe_members(tar: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members = tar.getmembers()
    for member in members:
        name = member.name
        if member.issym() or member.islnk():
            raise _Refused(UNREADABLE,
                           f"the gate overlay bundle carries a link {name!r}; links are refused")
        if not (member.isfile() or member.isdir()):
            raise _Refused(UNREADABLE,
                           f"the gate overlay bundle carries a special member {name!r}; only "
                           f"regular files and directories are allowed")
        if "\\" in name:
            raise _Refused(UNREADABLE,
                           f"the gate overlay bundle member {name!r} uses a backslash path")
        pure = PurePosixPath(name)
        if pure.is_absolute() or any(part == ".." for part in pure.parts):
            raise _Refused(UNREADABLE,
                           f"the gate overlay bundle member {name!r} escapes the bundle")
    return members


def _unpack_bundle(data: bytes, destination: Path) -> None:
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            members = _safe_members(tar)
            for member in members:
                target = destination / member.name
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                stream = tar.extractfile(member)
                if stream is None:
                    raise _Refused(UNREADABLE,
                                   f"the gate overlay bundle member {member.name!r} could not be "
                                   f"read")
                raw = stream.read(_MAX_MEMBER_BYTES + 1)
                if len(raw) > _MAX_MEMBER_BYTES:
                    raise _Refused(UNREADABLE,
                                   f"the gate overlay bundle member {member.name!r} is over the "
                                   f"{_MAX_MEMBER_BYTES:,}-byte ceiling")
                target.write_bytes(raw)
    except _Refused:
        raise
    except (OSError, EOFError, tarfile.TarError) as exc:
        raise _Refused(UNREADABLE,
                       f"the gate overlay bundle could not be unpacked ({exc})") from exc


_CACHE_BUNDLE = ".bundle"


def _bundle_member(data: bytes, name: str) -> bytes | None:
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for member in _safe_members(tar):
                if not member.isfile() or PurePosixPath(member.name).as_posix() != name:
                    continue
                stream = tar.extractfile(member)
                if stream is None:
                    return None
                raw = stream.read(_MAX_MEMBER_BYTES + 1)
                return raw if len(raw) <= _MAX_MEMBER_BYTES else None
    except (_Refused, OSError, EOFError, tarfile.TarError):
        return None
    return None


def _cache_entry_parts(cached: Path) -> tuple[Path, Path, Path] | None:
    if cached.is_symlink() or not cached.is_dir():
        return None
    gates = cached / FILE
    marker = cached / ".verified"
    bundle = cached / _CACHE_BUNDLE
    if gates.is_symlink() or not gates.is_file():
        return None
    if marker.is_symlink() or not marker.is_file():
        return None
    if bundle.is_symlink() or not bundle.is_file():
        return None
    return gates, marker, bundle


def _cache_file_matches(data: bytes, path: Path, name: str) -> bool:
    expected = _bundle_member(data, name)
    if expected is None:
        return not path.exists() and not path.is_symlink()
    return path.is_file() and path.read_bytes() == expected


def _cache_entry_verified(cached: Path, digest: str) -> bytes | None:
    """The bundle's bytes when the cache entry is what was pinned, else None. The caller reads the
    overlay from THESE bytes, never again from disk."""
    parts = _cache_entry_parts(cached)
    if parts is None:
        return None
    gates, marker, bundle = parts
    try:
        if marker.read_text(encoding="utf-8").strip() != digest:
            return None
        data = bundle.read_bytes()
        if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), digest):
            return None
        if not _cache_file_matches(data, gates, FILE):
            return None
        version = cached / "version"
        if version.is_symlink() or not _cache_file_matches(data, version, "version"):
            return None
    except OSError:
        return None
    return data


def _cache_entry_tampered(cached: Path, digest: str) -> bool:
    parts = _cache_entry_parts(cached)
    if parts is None:
        return False
    _gates, marker, _bundle = parts
    try:
        if marker.read_text(encoding="utf-8").strip() != digest:
            return False
    except OSError:
        return False
    return _cache_entry_verified(cached, digest) is None


def _unpacked_at(reference: str, digest: str) -> bytes:
    """The verified bytes of the pinned bundle, from the cache or fetched into it."""
    cache_root = _cache_root()
    cached = cache_root / digest
    if cached.exists() or cached.is_symlink():
        _refuse_others(cached)
    held = _cache_entry_verified(cached, digest)
    if held is not None:
        return held
    if _cache_entry_tampered(cached, digest):
        raise _Refused(
            UNVERIFIED,
            f"the cached gate overlay bundle at {cached} no longer matches its pinned "
            f"SHA-256 {digest}",
            f"remove {cached} so the bundle is fetched and verified again, or unset "
            f"{ENV_VAR}")
    if cached.is_symlink() or cached.is_file():
        cached.unlink()
    elif cached.exists():
        shutil.rmtree(cached, ignore_errors=True)
    source, _ = _reference_parts(reference)
    data = _bundle_bytes(source)
    actual = hashlib.sha256(data).hexdigest()
    if not hmac.compare_digest(actual, digest):
        raise _Refused(
            UNVERIFIED,
            f"the gate overlay bundle {_redact_reference(reference)!r} has SHA-256 {actual}, not "
            f"the pinned {digest}")
    staging = Path(tempfile.mkdtemp(prefix="unpack-", dir=cache_root))
    try:
        _unpack_bundle(data, staging)
        if not (staging / FILE).is_file():
            raise _Refused(UNREADABLE, f"the gate overlay bundle carries no {FILE} at its root")
        try:
            (staging / _CACHE_BUNDLE).write_bytes(data)
        except OSError as exc:
            raise _Refused(
                UNREADABLE,
                f"the gate overlay bundle cache copy could not be written ({exc})") from exc
        try:
            (staging / ".verified").write_text(digest + "\n", encoding="utf-8")
        except OSError as exc:
            raise _Refused(
                UNREADABLE,
                f"the gate overlay bundle cache marker could not be written ({exc})") from exc
        try:
            os.replace(staging, cached)
        except OSError as exc:
            if _cache_entry_verified(cached, digest) is None:
                raise _Refused(
                    UNREADABLE,
                    f"the gate overlay bundle cache entry {cached} could not be written "
                    f"({exc})") from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return data


def _load_bundle(reference: str) -> _Source:
    _source, digest = _reference_parts(reference)
    try:
        bundle = _unpacked_at(reference, digest)
    except OSError as exc:
        raise _Refused(
            UNREADABLE,
            f"the gate overlay bundle cache could not be used ({exc})") from exc
    data = _bundle_member(bundle, FILE)
    if data is None:
        raise _Refused(UNREADABLE, f"{FILE} could not be read from the gate overlay bundle")
    try:
        document = _parse_document(data)
    except (YAMLError, ValueError) as exc:
        raise _Refused(UNREADABLE, f"the bundle's {FILE} is not valid YAML: {exc}") from exc
    said = _bundle_member(bundle, "version") or b""
    lines = said.decode("utf-8", errors="ignore").strip().splitlines()
    stamp = Stamp(kind=BUNDLE, reference=_redact_reference(reference), sha256=digest,
                  version=lines[0] if lines else "")
    return _Source(document=document, stamp=stamp)


_SOURCE_KINDS = {DIR: _load_dir, BUNDLE: _load_bundle}


def build_overlay(kind: str, reference: str = "") -> _Source:
    builder = _SOURCE_KINDS.get(kind)
    if builder is None:
        raise ValueError(f"unknown gate overlay {kind!r} — known: "
                         f"{', '.join(sorted(_SOURCE_KINDS))}")
    return builder(reference)


def _check_and_tighten(document: object, base: dict) -> tuple[dict[str, dict[str, Any]],
                                                              tuple[str, ...]]:
    from beeverforge.orchestrator.validation import as_gate
    from beeverforge.policy import floor

    raw = {} if document is None else document
    if not isinstance(raw, dict):
        raise _Refused(
            OUT_OF_SCOPE,
            f"the gate overlay must be a YAML mapping with only validate and protected_paths, not "
            f"{type(raw).__name__}")
    extra = sorted(str(k) for k in raw if k not in ("validate", "protected_paths"))
    if extra:
        raise _Refused(
            OUT_OF_SCOPE,
            f"keys out of scope: {', '.join(extra)} — only `validate:` and `protected_paths:` "
            f"are allowed in the gate overlay")

    protected = raw.get("protected_paths", [])
    if not isinstance(protected, list) or not all(isinstance(p, str) for p in protected):
        raise _Refused(
            OUT_OF_SCOPE,
            f"`protected_paths:` must be a list of globs, not {type(protected).__name__}")
    paths = tuple(p.strip() for p in protected if p.strip())

    validate = raw.get("validate", {})
    if not isinstance(validate, dict):
        raise _Refused(
            OUT_OF_SCOPE,
            f"`validate:` must be a mapping of role → gate, not {type(validate).__name__}")

    base_validate = base.get("validate")
    base_validate = base_validate if isinstance(base_validate, dict) else {}
    baseline = set(base_validate) | set(floor.REQUIRED_VALIDATION_ROLES)
    gates: dict[str, dict[str, Any]] = {}
    for role, entry in validate.items():
        if not isinstance(role, str) or not role.strip():
            raise _Refused(OUT_OF_SCOPE, f"validate role {role!r} is not a non-empty name")
        if role.startswith(PREFIX):
            raise _Refused(
                OUT_OF_SCOPE,
                f"validate role {role!r}: the `{PREFIX}` prefix is reserved for gates the overlay "
                f"adds")
        if role in baseline:
            if role not in base_validate:
                raise _Refused(
                    LOOSENS,
                    f"baseline role {role!r} cannot be added by the gate overlay — the project "
                    f"declares this role itself")
            if not isinstance(entry, dict):
                raise _Refused(
                    LOOSENS,
                    f"baseline role {role!r} cannot be replaced by {type(entry).__name__} — an "
                    f"overlay may only promote it to blocking with `advisory: false`")
            changed = sorted(str(k) for k in entry if k != "advisory")
            if changed:
                raise _Refused(
                    LOOSENS,
                    f"baseline role {role!r} cannot set {', '.join(changed)} — the shipped "
                    f"command and timeout stay, and only `advisory: false` may be set")
            if entry.get("advisory") is not False:
                raise _Refused(
                    LOOSENS,
                    f"baseline role {role!r} may only set `advisory: false` to promote it to "
                    f"blocking (got {entry.get('advisory')!r})")
            shipped = as_gate(base_validate[role])
            if not shipped.advisory:
                raise _Refused(
                    LOOSENS,
                    f"baseline role {role!r} is already blocking and cannot be changed by the "
                    f"gate overlay")
            gates[role] = {"command": shipped.command, "advisory": False,
                           "timeout_minutes": shipped.timeout_minutes}
            continue

        if not isinstance(entry, dict):
            raise _Refused(
                OUT_OF_SCOPE,
                f"validate role {role!r} must be a mapping with command/advisory/timeout_minutes, "
                f"not {type(entry).__name__}")
        unknown = sorted(str(k) for k in entry
                         if k not in ("command", "advisory", "timeout_minutes"))
        if unknown:
            raise _Refused(
                OUT_OF_SCOPE,
                f"validate role {role!r} sets out-of-scope field(s): {', '.join(unknown)} — only "
                f"`command`, `advisory` and `timeout_minutes` are allowed")
        command = entry.get("command")
        if not isinstance(command, str) or not command.strip():
            raise _Refused(
                OUT_OF_SCOPE, f"validate role {role!r} needs a non-empty string `command`")
        if "advisory" in entry and not isinstance(entry["advisory"], bool):
            raise _Refused(
                OUT_OF_SCOPE, f"validate role {role!r} `advisory` must be true or false")
        timeout = entry.get("timeout_minutes")
        if "timeout_minutes" in entry and timeout is not None and (
                not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0):
            raise _Refused(
                OUT_OF_SCOPE,
                f"validate role {role!r} `timeout_minutes` must be a positive whole number")
        gate: dict[str, Any] = {"command": command,
                                "advisory": bool(entry.get("advisory", False))}
        if timeout is not None:
            gate["timeout_minutes"] = timeout
        gates[f"{PREFIX}{role}"] = gate
    return gates, paths


def _refused_state(code: str, text: str, remedy: str = "") -> OverlayState:
    message = f"{code} {text}"
    log.error("%s", message)
    return OverlayState(status="refused", code=code, message=message,
                        remedy=remedy or _REMEDY.get(code, f"unset {ENV_VAR}"))


@lru_cache(maxsize=1)
def state() -> OverlayState:
    reference = environ.deployment_setting(ENV_VAR)
    kind = environ.deployment_setting(KIND_VAR).lower()
    if not reference:
        return OverlayState()
    try:
        source = build_overlay(kind or DIR, reference)
        from beeverforge.policy.presets import shipped_floor_document

        base = shipped_floor_document() or {}
        gates, paths = _check_and_tighten(source.document, base)
    except _Refused as exc:
        return _refused_state(exc.code, exc.text, exc.remedy)
    except ValueError as exc:
        return _refused_state(OUT_OF_SCOPE, str(exc))
    overlay = LoadedOverlay(stamp=source.stamp, gates=gates, protected_paths=paths)
    entries = "; ".join(
        f"{role}={gate['command']}" if gate.get("command") else f"{role}"
        for role, gate in gates.items()) or "-"
    log.info("%s kind=%s reference=%s sha256=%s commit=%s version=%s entries=%s "
             "protected_paths=%s", APPLIED, source.stamp.kind, source.stamp.reference,
             source.stamp.sha256, source.stamp.commit or "-", source.stamp.version or "-",
             entries, ", ".join(paths) or "-")
    return OverlayState(status="applied", overlay=overlay)


def current() -> LoadedOverlay | None:
    """The applied overlay, or None when unset or refused. Cached once per process."""
    return state().overlay


def doctor_state() -> OverlayState:
    """What the doctor prints for this deployment, resolved the way the job resolves it."""
    return state()


def refusal() -> str:
    """Why this deployment's overlay is refused, or "" when it is not."""
    resolved = state()
    return resolved.message if resolved.status == "refused" else ""


def merge_into(base: dict) -> dict | None:
    """Merge this deployment's overlay into the shipped floor document, or None when refused."""
    resolved = state()
    if resolved.status == "refused":
        return None
    overlay = resolved.overlay
    if resolved.status != "applied" or overlay is None:
        return base
    merged = dict(base)
    if overlay.gates:
        current_validate = base.get("validate")
        if isinstance(current_validate, dict) or current_validate is None:
            next_validate = dict(current_validate or {})
            next_validate.update(overlay.gates)
            merged["validate"] = next_validate
    if overlay.protected_paths:
        current_paths = base.get("protected_paths")
        if isinstance(current_paths, list):
            merged["protected_paths"] = [*current_paths,
                                         *(p for p in overlay.protected_paths
                                           if p not in current_paths)]
        elif current_paths is None:
            merged["protected_paths"] = list(overlay.protected_paths)
    return merged


from beeverforge.policy.presets import register_floor_cache  # noqa: E402 — breaks the cycle

register_floor_cache(state)
