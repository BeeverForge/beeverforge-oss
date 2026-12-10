"""Whether a file somebody sent holds a credential anywhere in it — read whole, or not carried.

WHY IT EXISTS. An archive of a project's memory (`memory_archive`) promises that no credential
leaves in it. Text goes through the redactor; a file somebody sent is bytes, and the formats people
send keep their text where no plain reading of the bytes finds it: a Word, Excel or PowerPoint file
is a ZIP of deflated XML, Word splits a word across runs, a PDF compresses its pages and draws
their text through its fonts, a picture keeps a compressed comment, an e-mail carries its body in
base64, a UTF-16 text file puts a NUL between every letter. A token in any of them passed a scan
of the printable bytes unseen (review of #752).

EVERY READING, NOT ONE. `credential_in` asks the redactor about every text the file yields:

  - its printable bytes, and the same read as UTF-16 either way round;
  - every member of a ZIP, every stream of a PDF and every compressed chunk of a PNG, inflated,
    and each read again the same way, nested to `DEPTH`;
  - every run of base64 in any of those, decoded (and inflated, when it is), read again;
  - every part of an e-mail, decoded as its headers say;
  - the text the deployment's own reading rows extract — Word, Excel, PowerPoint, PDF, e-mail —
    which joins what the format split (a word across runs, a PDF's text through its fonts).

FAIL CLOSED. A file one of those cannot open whole raises `Unreadable`, with why: a ZIP or a PDF
that does not parse, an encrypted part or document, a stream in an encoding not read here, an old
binary office file (the format a password-protected one is kept in too), a file that unpacks past
`MAX_BYTES` or nests past `DEPTH`. Carrying a file nobody read would make the promise a guess.

WHAT IT DOES NOT READ, said rather than implied: the pixels of a picture or a scanned page. A
photograph of a token is not text, here or anywhere the redactor runs; the images' own text — a
comment, a caption — is read. No reading here calls a model: the rows that read pixels (OCR, a
vision model) are never asked, so an export sends no client's file anywhere.
"""

from __future__ import annotations

import base64
import binascii
import email
import io
import re
import urllib.parse
import zipfile
import zlib
from collections.abc import Iterator
from email import policy
from pathlib import PurePosixPath

#: How deep a file may nest — a ZIP in an e-mail, base64 in a part of it — before it is not read.
DEPTH = 6
#: How much a file may unpack to, all readings together, before it is not read: past it a file is
#: the shape of a bomb, and reading on would hold the export up and the memory with it.
MAX_BYTES = 512 * 1024 * 1024
#: The most parts one ZIP may hold.
MAX_MEMBERS = 10_000

_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_PNG = b"\x89PNG\r\n\x1a\n"
#: Every byte that is not printable ASCII (or a tab or a line end) read as a space — what
#: `strings` reads. Not `latin-1`: a byte such as 0xff decodes to a letter there, and a token
#: right after it is then no word of its own to the redactor's shapes (`\b`).
_PRINTABLE = bytes(b if 32 <= b < 127 or b in (9, 10, 13) else 32 for b in range(256))
#: A run of base64 long enough to hide a credential in, line breaks allowed (e-mail wraps at 76).
_BASE64 = re.compile(r"(?:[A-Za-z0-9+/]{4}[ \t]*(?:\r?\n[ \t]*)?){12,}"
                     r"(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?")
#: The PDF filters that leave text to read once undone, and those whose output is pixels.
_INFLATE = {b"FlateDecode", b"Fl"}
_HEX = {b"ASCIIHexDecode", b"AHx"}
_A85 = {b"ASCII85Decode", b"A85"}
_PIXELS = {b"DCTDecode", b"DCT", b"JPXDecode", b"JBIG2Decode", b"CCITTFaxDecode", b"CCF"}
#: The document types whose text this deployment's rows read without a model.
_ROWS = {"docx": "DocxRow", "xlsx": "XlsxRow", "pptx": "PptxRow"}


class Unreadable(Exception):
    """A file this cannot read whole — its sentence says why, in the words of the file."""


class _Budget:
    def __init__(self) -> None:
        self.left = MAX_BYTES

    def spend(self, n: int) -> None:
        self.left -= n
        if self.left < 0:
            raise Unreadable(f"it unpacks to more than {MAX_BYTES // (1024 * 1024)} MB")


def holds_a_credential(text: str) -> bool:
    """What the redactor would change in `text` — the one definition of a credential here."""
    from beeverforge.product.model import scrub_credentials

    return scrub_credentials(text) != text


def printable(data: bytes) -> str:
    """`data`'s printable ASCII runs, every other byte a space."""
    return data.translate(_PRINTABLE).decode("ascii")


def credential_in(data: bytes, kind: str) -> bool:
    """Whether any reading of `data`, a file of document type `kind`, holds a credential. RAISES
    `Unreadable` for a file not read whole."""
    budget = _Budget()
    return any(holds_a_credential(text) for text in _readings(data, kind, budget, depth=0))


def _readings(data: bytes, kind: str, budget: _Budget, *, depth: int) -> Iterator[str]:
    if depth > DEPTH:
        raise Unreadable(f"it nests one file in another more than {DEPTH} deep")
    budget.spend(len(data))
    plain = printable(data)
    yield plain
    if b"\x00" in data:
        for codec in ("utf-16-le", "utf-16-be"):
            yield data.decode(codec, "replace").encode("ascii", "replace").translate(
                _PRINTABLE).decode("ascii")
    if data.startswith(_OLE):
        raise Unreadable("it is in an old binary office format, or password-protected, which "
                         "this deployment does not read")
    if data.startswith(b"PK\x03\x04") or kind in _ROWS:
        yield from _zip(data, budget, depth=depth)
    if data.lstrip()[:5] == b"%PDF-" or kind == "pdf":
        yield from _pdf(data, budget, depth=depth)
    if data.startswith(_PNG):
        yield from _png(data, budget, depth=depth)
    if data.startswith(b"\x1f\x8b"):
        yield from _readings(_inflate(data, 31, "a gzip stream"), "", budget, depth=depth + 1)
    if kind == "email":
        yield from _email(data, budget, depth=depth)
    yield from _row_text(data, kind)
    for found in _BASE64.finditer(plain):
        yield from _base64(found.group(0), budget, depth=depth)


def _inflate(data: bytes, wbits: int, what: str) -> bytes:
    inflater = zlib.decompressobj(wbits)
    try:
        out = inflater.decompress(data, MAX_BYTES + 1)
    except zlib.error as exc:
        raise Unreadable(f"{what} in it could not be inflated ({exc})") from None
    if len(out) > MAX_BYTES:
        raise Unreadable(f"{what} in it unpacks to more than {MAX_BYTES // (1024 * 1024)} MB")
    return out


def _zip(data: bytes, budget: _Budget, *, depth: int) -> Iterator[str]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        members = archive.infolist()
    except (zipfile.BadZipFile, ValueError, OSError) as exc:
        raise Unreadable(f"it is not the ZIP archive its type says it is ({exc})") from None
    if len(members) > MAX_MEMBERS:
        raise Unreadable(f"it holds {len(members)} parts, more than the {MAX_MEMBERS} read here")
    for member in members:
        if member.flag_bits & 0x1:
            raise Unreadable(f"its part {member.filename} is encrypted")
        if member.file_size > budget.left:
            raise Unreadable(f"it unpacks to more than {MAX_BYTES // (1024 * 1024)} MB")
        try:
            inner = archive.read(member)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, ValueError, OSError,
                zlib.error, EOFError) as exc:
            raise Unreadable(f"its part {member.filename} could not be read ({exc})") from None
        yield from _readings(inner, _type_of(member.filename), budget, depth=depth + 1)


def _pdf(data: bytes, budget: _Budget, *, depth: int) -> Iterator[str]:
    if re.search(rb"/Encrypt\b", data):
        raise Unreadable("it is an encrypted PDF")
    for opened in re.finditer(rb"(?<![A-Za-z])stream(?:\r\n|\n|\r)", data):
        start = opened.end()
        end = data.find(b"endstream", start)
        if end < 0:
            raise Unreadable("a stream of the PDF never ends")
        head = data[max(0, opened.start() - 2048):opened.start()]
        head = head[head.rfind(b" obj") + 1:] if b" obj" in head else head
        named = list(re.finditer(rb"/Filter\s*(\[[^\]]*\]|/[A-Za-z0-9]+)", head))
        filters = re.findall(rb"/([A-Za-z0-9]+)", named[-1].group(1)) if named else []
        body = data[start:end]
        for step in filters:
            if step in _PIXELS:
                body = b""
                break
            if step in _INFLATE:
                body = _inflate(body, 15, "a compressed stream of the PDF")
            elif step in _HEX:
                hexed = re.sub(rb"[^0-9A-Fa-f]", b"", body.split(b">", 1)[0])
                body = binascii.unhexlify(hexed + b"0" * (len(hexed) % 2))
            elif step in _A85:
                try:
                    body = base64.a85decode(body.strip().removesuffix(b"~>").removeprefix(b"<~"))
                except ValueError as exc:
                    raise Unreadable(f"a stream of the PDF is not ASCII85 ({exc})") from None
            else:
                raise Unreadable(f"a stream of the PDF is encoded with /{step.decode()}, which is "
                                 f"not read here")
        if body:
            yield from _readings(body, "", budget, depth=depth + 1)


def _png(data: bytes, budget: _Budget, *, depth: int) -> Iterator[str]:
    at = len(_PNG)
    while at + 8 <= len(data):
        size = int.from_bytes(data[at:at + 4], "big")
        kind, body = data[at + 4:at + 8], data[at + 8:at + 8 + size]
        at += 12 + size
        if kind == b"zTXt":
            text = body.split(b"\x00", 1)[1][1:] if b"\x00" in body else b""
            yield from _readings(_inflate(text, 15, "a compressed comment"), "", budget,
                                 depth=depth + 1)
        elif kind == b"iTXt" and b"\x00" in body:
            rest = body.split(b"\x00", 1)[1]
            if rest[:1] == b"\x01":
                text = rest[2:].split(b"\x00", 2)[-1]
                yield from _readings(_inflate(text, 15, "a compressed caption"), "", budget,
                                     depth=depth + 1)
        if kind == b"IEND":
            return


def _email(data: bytes, budget: _Budget, *, depth: int) -> Iterator[str]:
    try:
        message = email.message_from_bytes(data, policy=policy.compat32)
        parts = [part for part in message.walk() if not part.is_multipart()]
    except Exception as exc:  # noqa: BLE001 — a message the parser cannot hold is not read whole
        raise Unreadable(f"it is not an e-mail this reads whole ({exc})") from None
    for part in parts:
        body = part.get_payload(decode=True)
        if isinstance(body, bytes) and body:
            yield from _readings(body, _type_of(part.get_filename() or ""), budget,
                                 depth=depth + 1)


def _base64(run: str, budget: _Budget, *, depth: int) -> Iterator[str]:
    try:
        decoded = base64.b64decode(re.sub(r"\s+", "", run) + "==", validate=False)
    except (binascii.Error, ValueError):
        return
    if not decoded:
        return
    yield from _readings(decoded, "", budget, depth=depth + 1)
    for wbits in (-15, 15):
        try:
            inflated = zlib.decompressobj(wbits).decompress(decoded, MAX_BYTES + 1)
        except zlib.error:
            continue
        if inflated:
            budget.spend(len(inflated))
            yield printable(inflated)
            yield urllib.parse.unquote(printable(inflated))


def _row_text(data: bytes, kind: str) -> Iterator[str]:
    """The text this deployment's own rows read in `data` — none of them a model."""
    from beeverforge.adapters.extract import office
    from beeverforge.adapters.extract.base import Source
    from beeverforge.adapters.extract.mail import EmailRow
    from beeverforge.adapters.extract.pdf import PdfRow

    if kind in _ROWS:
        row = getattr(office, _ROWS[kind])()
    elif kind == "pdf":
        row = PdfRow()
    elif kind == "email":
        row = EmailRow()
    else:
        return
    read = row.extract(Source(path=f"sent.{kind}", type=kind, data=data, digest=""))
    if read.readable:
        yield read.text
        yield read.title
    elif not (read.fallback == "scanned" or read.reason == "it holds no text"):
        # a PDF with no text layer is pictures (read above for what text it keeps); any other
        # refusal of the row's is a file it could not open
        raise Unreadable(read.reason)


def _type_of(name: str) -> str:
    from beeverforge.adapters.extract.registry import document_type

    return document_type(PurePosixPath(name).name) if name else ""


__all__ = ["DEPTH", "MAX_BYTES", "Unreadable", "credential_in", "holds_a_credential",
           "printable"]
