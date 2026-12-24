"""Checking a handoff folder or `.zip`: `take`, `refuse` or `unreadable`, one sentence per file.

A handoff is what a producer hands to a deployment: `.beeverforge/handoff.yaml`, optional
`.beeverforge/answers.yaml`, requirements, facts and documents. The contract's models and limits
are `beeverforge/contracts/handoff.py`; this module is the path rules, the YAML rules and the
verdict.

THE ORDER IS THE CONTRACT. Path rules apply before any reader opens a file: a link, a path that
climbs out, a size past a limit, a duplicate member, or anything hidden besides the contract's own
two files refuses the handoff whole. Then the manifest and answers are decoded as UTF-8 and read
through the core's YAML door (`yaml_io.load`), which refuses anchors, aliases, deep nesting and
oversized documents before building a value. Only then are the models validated.

A failure of the check itself raises `HandoffCheckError` with a sentence; it is never returned as
a refusal.
"""

from __future__ import annotations

import logging
import os
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import ValidationError

from beeverforge import namespace
from beeverforge.contracts.handoff import (
    FORMER_READ_UNTIL,
    FORMER_SCHEMA,
    MAX_ANSWER,
    MAX_ANSWERS,
    MAX_ASK,
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_LANGUAGE,
    MAX_NAME,
    MAX_ORDER,
    MAX_PATH_CHARS,
    MAX_QUESTION,
    MAX_QUESTIONS,
    MAX_TOTAL_BYTES,
    SCHEMA,
    SUPPORTED_SCHEMAS,
    HandoffAnswer,
    HandoffAnswers,
    HandoffManifest,
    HandoffQuestion,
)
from beeverforge.contracts.handoff import refusal as _model_refusal
from beeverforge.util import utf8, yaml_io

log = logging.getLogger("beeverforge.handoff")

TAKE, REFUSE, UNREADABLE = "take", "refuse", "unreadable"
VERDICTS = (TAKE, REFUSE, UNREADABLE)

#: The two files the contract defines under the contract's folder.
MANIFEST = "handoff.yaml"
ANSWERS = "answers.yaml"


class HandoffCheckError(RuntimeError):
    """The check itself failed, with one sentence saying so — never a verdict of refusal."""


@dataclass(frozen=True)
class Finding:
    """One thing wrong, by file, in one sentence."""

    file: str
    sentence: str

    def as_dict(self) -> dict:
        return {"file": self.file, "sentence": self.sentence}


@dataclass
class CheckResult:
    """The check's answer: `take`, `refuse` or `unreadable`, its findings and any notes."""

    verdict: str
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"verdict": self.verdict,
                "findings": [f.as_dict() for f in self.findings],
                "notes": list(self.notes)}


@dataclass
class _Entry:
    path: str
    source: object
    size: int
    is_directory: bool = False


class _Unreadable(Exception):
    def __init__(self, finding: Finding) -> None:
        super().__init__(finding.sentence)
        self.finding = finding


class _Refusal(Exception):
    def __init__(self, finding: Finding) -> None:
        super().__init__(finding.sentence)
        self.finding = finding


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def _shown(text: object) -> str:
    return _one_line(str(text)).replace("`", "'")[:120]


def _finding(where: object, tail: str) -> Finding:
    shown = _shown(where)
    said = _one_line(tail)
    if not said.endswith("."):
        said += "."
    return Finding(shown, f"`{shown}` {said}")


def _reason(exc: BaseException) -> str:
    return _one_line(getattr(exc, "strerror", None) or str(exc) or type(exc).__name__)[:160]


# ── the two readers ─────────────────────────────────────────────────────────────────────────────

def _mapping(raw: object) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"must be a mapping, not {type(raw).__name__}")
    if not all(isinstance(key, str) for key in raw):
        raise ValueError("has a key that is not text")
    return raw


def read_manifest(text: str) -> HandoffManifest:
    """The handoff manifest in `text`; raises `ValueError` in one sentence."""
    try:
        raw = yaml_io.load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"is not valid YAML: {_one_line(str(exc))[:200]}") from None
    try:
        return HandoffManifest.model_validate(_mapping(raw))
    except ValidationError as exc:
        raise ValueError(_model_refusal(exc)) from None
    except ValueError as exc:
        if str(exc) == "has a key that is not text":
            raise
        raise ValueError(_one_line(str(exc))) from None


def read_answers(text: str) -> HandoffAnswers:
    """The handoff answers in `text`; raises `ValueError` in one sentence."""
    try:
        raw = yaml_io.load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"is not valid YAML: {_one_line(str(exc))[:200]}") from None
    try:
        return HandoffAnswers.model_validate(_mapping(raw))
    except ValidationError as exc:
        raise ValueError(_model_refusal(exc)) from None
    except ValueError as exc:
        if str(exc) == "has a key that is not text":
            raise
        raise ValueError(_one_line(str(exc))) from None


# ── the paths ───────────────────────────────────────────────────────────────────────────────────

def _raise_walk_error(exc: OSError) -> None:
    raise exc


def _normal_path(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    text = raw.replace("\\", "/")
    if not text or "\x00" in text or any(ord(ch) < 32 for ch in text):
        return ""
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        return ""
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        return ""
    return "/".join(parts)


def _contract_dir(paths: list[str] | dict[str, _Entry]) -> str:
    names = list(paths)
    if any(name.startswith(f"{namespace.DIR}/") for name in names):
        return namespace.DIR
    if any(name.startswith(f"{namespace.FORMER_DIR}/") for name in names):
        return namespace.FORMER_DIR
    return namespace.DIR


def _path_findings(entries: list[_Entry]) -> list[Finding]:
    paths = [entry.path for entry in entries if not entry.is_directory]
    folder = _contract_dir(paths)
    allowed = {f"{folder}/{MANIFEST}", f"{folder}/{ANSWERS}"}
    out: list[Finding] = []
    for entry in entries:
        path = entry.path
        if entry.is_directory:
            if path in namespace.DIRS:
                if path != folder:
                    out.append(_finding(
                        path, f"is {path}/, which is not read beside {folder}/"))
                continue
            if any(path.startswith(f"{directory}/") for directory in namespace.DIRS):
                if not path.startswith(f"{folder}/"):
                    other = path.split("/", 1)[0]
                    out.append(_finding(
                        path, f"is under {other}/, which is not read beside {folder}/"))
                else:
                    out.append(_finding(
                        path, f"is not a directory the contract defines under {folder}/; only "
                              f"`{folder}/{MANIFEST}` and `{folder}/{ANSWERS}` live there"))
            elif any(part.startswith(".") for part in path.split("/")):
                out.append(_finding(
                    path, f"is hidden; only `{folder}/{MANIFEST}` and `{folder}/{ANSWERS}` may "
                          f"be hidden"))
            continue
        if len(path) > MAX_PATH_CHARS:
            out.append(_finding(
                path, f"is {len(path)} characters, over the {MAX_PATH_CHARS}-character path "
                      f"limit"))
        if any(path.startswith(f"{directory}/") for directory in namespace.DIRS):
            if not path.startswith(f"{folder}/"):
                other = path.split("/", 1)[0]
                out.append(_finding(
                    path, f"is under {other}/, which is not read beside {folder}/"))
            elif path not in allowed:
                out.append(_finding(
                    path, f"is not a file the contract defines under {folder}/; only "
                          f"`{folder}/{MANIFEST}` and `{folder}/{ANSWERS}` live there"))
        elif any(part.startswith(".") for part in path.split("/")):
            out.append(_finding(
                path, f"is hidden; only `{folder}/{MANIFEST}` and `{folder}/{ANSWERS}` may be "
                      f"hidden"))
    return out


def _read_folder(root: Path) -> tuple[list[_Entry], list[Finding]]:
    entries: list[_Entry] = []
    findings: list[Finding] = []
    count = total = 0
    try:
        for here, folders, files in os.walk(root, followlinks=False,
                                             onerror=_raise_walk_error):
            rel = Path(here).relative_to(root).as_posix()
            rel = "" if rel == "." else rel
            kept: list[str] = []
            for folder in sorted(folders):
                path = f"{rel}/{folder}" if rel else folder
                full = Path(here) / folder
                try:
                    info = full.lstat()
                except OSError as exc:
                    raise _Unreadable(_finding(
                        path, f"could not be read: {_reason(exc)}")) from None
                if stat.S_ISLNK(info.st_mode):
                    findings.append(_finding(path, "is a link; a handoff holds no links"))
                    continue
                kept.append(folder)
                entries.append(_Entry(path, full, 0, is_directory=True))
            folders[:] = kept
            for name in sorted(files):
                path = f"{rel}/{name}" if rel else name
                full = Path(here) / name
                try:
                    info = full.lstat()
                except OSError as exc:
                    raise _Unreadable(_finding(
                        path, f"could not be read: {_reason(exc)}")) from None
                if stat.S_ISLNK(info.st_mode):
                    findings.append(_finding(path, "is a link; a handoff holds no links"))
                    continue
                if not stat.S_ISREG(info.st_mode):
                    findings.append(_finding(path, "is not a regular file"))
                    continue
                count += 1
                if count > MAX_FILES:
                    findings.append(_finding(
                        path, f"is one file past the limit of {MAX_FILES} files"))
                    return entries, findings
                size = max(0, int(info.st_size))
                if size > MAX_FILE_BYTES:
                    findings.append(_finding(
                        path, f"is {size} bytes, over the {MAX_FILE_BYTES}-byte limit for one "
                              f"file"))
                    continue
                total += size
                if total > MAX_TOTAL_BYTES:
                    findings.append(_finding(
                        path, f"brings the handoff to {total} bytes, over the "
                              f"{MAX_TOTAL_BYTES}-byte limit"))
                    return entries, findings
                entries.append(_Entry(path, full, size))
    except OSError as exc:
        raise _Unreadable(_finding(str(root), f"could not be read: {_reason(exc)}")) from None
    return entries, findings


def _read_zip(source: Path) -> tuple[list[_Entry], list[Finding]]:
    entries: list[_Entry] = []
    findings: list[Finding] = []
    seen: set[str] = set()
    count = total = 0
    try:
        with zipfile.ZipFile(source) as archive:
            for info in archive.infolist():
                raw = info.filename
                if info.is_dir():
                    if stat.S_ISLNK(info.external_attr >> 16):
                        findings.append(_finding(
                            _shown(raw.rstrip("/")), "is a link; a handoff holds no links"))
                        continue
                    text = raw.replace("\\", "/")
                    if not text.startswith("/") and all(part in ("", ".")
                                                       for part in text.split("/")):
                        continue
                    name = _normal_path(raw)
                    if not name:
                        findings.append(_finding(
                            _shown(raw), "climbs out of the folder; a handoff path must be "
                                         "relative and stay inside it"))
                    else:
                        entries.append(_Entry(name, info, 0, is_directory=True))
                    continue
                count += 1
                if count > MAX_FILES:
                    findings.append(_finding(
                        _shown(raw), f"is one file past the limit of {MAX_FILES} files"))
                    return entries, findings
                name = _normal_path(raw)
                if not name:
                    findings.append(_finding(
                        _shown(raw), "climbs out of the folder; a handoff path must be "
                                     "relative and stay inside it"))
                    continue
                if name in seen:
                    findings.append(_finding(name, "appears more than once in the archive"))
                    continue
                seen.add(name)
                mode = info.external_attr >> 16
                if mode and stat.S_ISLNK(mode):
                    findings.append(_finding(name, "is a link; a handoff holds no links"))
                    continue
                if info.flag_bits & 0x1:
                    raise _Unreadable(_finding(
                        name, "is encrypted; a handoff archive is read without a password"))
                size = max(0, int(info.file_size))
                if size > MAX_FILE_BYTES:
                    findings.append(_finding(
                        name, f"is {size} bytes, over the {MAX_FILE_BYTES}-byte limit for one "
                              f"file"))
                    continue
                total += size
                if total > MAX_TOTAL_BYTES:
                    findings.append(_finding(
                        name, f"brings the handoff to {total} bytes, over the "
                              f"{MAX_TOTAL_BYTES}-byte limit"))
                    return entries, findings
                entries.append(_Entry(name, info, size))
    except _Unreadable:
        raise
    except (OSError, EOFError, zipfile.BadZipFile, RuntimeError, NotImplementedError, ValueError,
            zlib.error) as exc:
        raise _Unreadable(_finding(source.name, f"is not a readable .zip archive: "
                                                f"{_reason(exc)}")) from None
    return entries, findings


# ── reading the contract's two files ────────────────────────────────────────────────────────────

def _read_folder_entry(entry: _Entry) -> bytes:
    fd: int | None = None
    try:
        fd = os.open(entry.source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise _Refusal(_finding(entry.path, "is not a regular file"))
        with os.fdopen(fd, "rb") as handle:
            fd = None
            data = handle.read(MAX_FILE_BYTES + 1)
    except _Refusal:
        raise
    except OSError as exc:
        raise _Unreadable(_finding(entry.path, f"could not be read: {_reason(exc)}")) from None
    finally:
        if fd is not None:
            os.close(fd)
    if len(data) > MAX_FILE_BYTES:
        raise _Refusal(_finding(
            entry.path, f"is more than {MAX_FILE_BYTES} bytes, over the limit for one file"))
    return data


def _read_zip_entry(entry: _Entry, archive: zipfile.ZipFile) -> bytes:
    try:
        with archive.open(entry.source) as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except (OSError, EOFError, zipfile.BadZipFile, RuntimeError, NotImplementedError, ValueError,
            zlib.error) as exc:
        raise _Unreadable(_finding(
            entry.path, f"could not be read from the archive: {_reason(exc)}")) from None
    if len(data) > MAX_FILE_BYTES:
        raise _Refusal(_finding(
            entry.path, f"is more than {MAX_FILE_BYTES} bytes, over the limit for one file"))
    return data


def _parse(shown: str, data: bytes, reader, findings: list[Finding], notes: list[str]):
    text, unread = utf8.decode(data, shown)
    if text is None:
        findings.append(Finding(shown, unread))
        return None
    try:
        value = reader(text)
    except ValueError as exc:
        findings.append(_finding(shown, str(exc)))
        return None
    if getattr(value, "schema", "") == FORMER_SCHEMA:
        notes.append(f"`{shown}` is the former contract name {FORMER_SCHEMA}; read until "
                     f"BeeverForge {FORMER_READ_UNTIL}.")
    return value


# ── the check ───────────────────────────────────────────────────────────────────────────────────

def _check(source: Path) -> CheckResult:
    try:
        info = source.lstat()
    except FileNotFoundError:
        return CheckResult(UNREADABLE, [_finding(str(source), "does not exist")])
    except OSError as exc:
        return CheckResult(UNREADABLE, [_finding(str(source), f"could not be read: "
                                                               f"{_reason(exc)}")])
    if stat.S_ISLNK(info.st_mode):
        return CheckResult(REFUSE, [_finding(
            str(source), "is a link; a handoff is a folder or a .zip, never a link")])
    if stat.S_ISDIR(info.st_mode):
        try:
            entries, findings = _read_folder(source)
        except _Unreadable as exc:
            return CheckResult(UNREADABLE, [exc.finding])
    elif stat.S_ISREG(info.st_mode) and source.name.lower().endswith(".zip"):
        try:
            entries, findings = _read_zip(source)
        except _Unreadable as exc:
            return CheckResult(UNREADABLE, [exc.finding])
    else:
        return CheckResult(UNREADABLE, [_finding(
            str(source), "is not a folder or a .zip")])
    if findings:
        return CheckResult(REFUSE, findings)
    findings = _path_findings(entries)
    if findings:
        return CheckResult(REFUSE, findings)
    by_path = {entry.path: entry for entry in entries if not entry.is_directory}
    folder = _contract_dir(by_path)
    manifest_path, answers_path = f"{folder}/{MANIFEST}", f"{folder}/{ANSWERS}"
    manifest_entry = by_path.get(manifest_path)
    if manifest_entry is None:
        return CheckResult(REFUSE, [_finding(manifest_path, "is missing; a handoff needs it")])
    answers_entry = by_path.get(answers_path)
    try:
        if stat.S_ISDIR(info.st_mode):
            manifest_data = _read_folder_entry(manifest_entry)
            answers_data = (_read_folder_entry(answers_entry) if answers_entry else None)
        else:
            try:
                with zipfile.ZipFile(source) as archive:
                    manifest_data = _read_zip_entry(manifest_entry, archive)
                    answers_data = (_read_zip_entry(answers_entry, archive)
                                    if answers_entry else None)
            except (OSError, EOFError, zipfile.BadZipFile, RuntimeError, NotImplementedError,
                    ValueError, zlib.error) as exc:
                raise _Unreadable(_finding(
                    source.name, f"is not a readable .zip archive: {_reason(exc)}")) from None
    except _Refusal as exc:
        return CheckResult(REFUSE, [exc.finding])
    except _Unreadable as exc:
        return CheckResult(UNREADABLE, [exc.finding])
    findings: list[Finding] = []
    notes: list[str] = []
    _parse(manifest_path, manifest_data, read_manifest, findings, notes)
    if answers_data is not None:
        _parse(answers_path, answers_data, read_answers, findings, notes)
    if findings:
        return CheckResult(REFUSE, findings)
    return CheckResult(TAKE, [], notes)


def check(source: str | Path) -> CheckResult:
    """Check `source`, a folder or a `.zip`: `CheckResult` whose verdict is `take`, `refuse` or
    `unreadable`. A failure of the check itself raises `HandoffCheckError`."""
    try:
        return _check(Path(source))
    except HandoffCheckError:
        raise
    except Exception as exc:  # noqa: BLE001 — a failed check is never read as a refusal
        said = _one_line(str(exc)) or type(exc).__name__
        raise HandoffCheckError(f"the handoff check failed: {said[:300]}") from exc


__all__ = [
    "ANSWERS", "FORMER_READ_UNTIL", "FORMER_SCHEMA", "MANIFEST", "MAX_ANSWER", "MAX_ANSWERS",
    "MAX_ASK", "MAX_FILE_BYTES", "MAX_FILES", "MAX_LANGUAGE", "MAX_NAME", "MAX_ORDER",
    "MAX_PATH_CHARS", "MAX_QUESTION", "MAX_QUESTIONS", "MAX_TOTAL_BYTES", "REFUSE", "SCHEMA",
    "SUPPORTED_SCHEMAS", "TAKE", "UNREADABLE", "VERDICTS", "CheckResult", "Finding",
    "HandoffAnswer", "HandoffAnswers", "HandoffCheckError", "HandoffManifest", "HandoffQuestion",
    "check", "read_answers", "read_manifest",
]
