"""As much of PostgreSQL's wire protocol as this service needs, so that nothing is downloaded:
one query with parameters, text in and text out, on a connection of its own. No password: the
database trusts the network it is on, which only its own product reaches."""

from __future__ import annotations

import socket
import struct
from urllib.parse import urlsplit


class DatabaseError(Exception):
    pass


def _message(kind: bytes, body: bytes) -> bytes:
    return kind + struct.pack("!I", len(body) + 4) + body


def _text(value: str) -> bytes:
    return value.encode() + b"\0"


def _exactly(stream, n: int) -> bytes:
    got = stream.read(n)
    if len(got) != n:
        raise ConnectionError("the database closed the connection")
    return got


def _until_ready(stream) -> list[list[str]]:
    rows, failed = [], ""
    while True:
        kind, size = struct.unpack("!cI", _exactly(stream, 5))
        body = _exactly(stream, size - 4)
        if kind == b"R" and struct.unpack("!I", body[:4])[0] != 0:
            raise DatabaseError("the database asks for a password, and this service has none")
        if kind == b"D":
            row, at = [], 2
            for _ in range(struct.unpack("!H", body[:2])[0]):
                length = struct.unpack("!i", body[at:at + 4])[0]
                at += 4
                row.append("" if length < 0 else body[at:at + length].decode())
                at += max(length, 0)
            rows.append(row)
        if kind == b"E":
            fields = {f[:1]: f[1:].decode(errors="replace") for f in body.split(b"\0") if f}
            failed = fields.get(b"M", "the database refused the query")
            if fields.get(b"C") == "57P03":      # starting up: worth asking again
                raise ConnectionError(failed)
        if kind == b"Z":
            if failed:
                raise DatabaseError(failed)
            return rows


def query(url: str, sql: str, *given: str) -> list[list[str]]:
    at = urlsplit(url)
    with socket.create_connection((at.hostname, at.port or 5432), timeout=10) as wire:
        stream = wire.makefile("rb")
        hello = struct.pack("!I", 196608) + b"".join(
            _text(part) for part in ("user", at.username, "database", at.path.lstrip("/"))) + b"\0"
        wire.sendall(struct.pack("!I", len(hello) + 4) + hello)
        _until_ready(stream)
        values = b"".join(struct.pack("!I", len(v.encode())) + v.encode() for v in given)
        wire.sendall(
            _message(b"P", _text("") + _text(sql) + struct.pack("!H", 0))
            + _message(b"B", _text("") + _text("") + struct.pack("!HH", 0, len(given)) + values
                       + struct.pack("!H", 0))
            + _message(b"E", _text("") + struct.pack("!I", 0))
            + _message(b"S", b""))
        rows = _until_ready(stream)
        wire.sendall(_message(b"X", b""))
        return rows
