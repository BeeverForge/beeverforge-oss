"""Every payload the engine keeps is sealed with a key derived from the installation's (ADR-0070).

It is a codec on the one data converter the factory's clients and workers are made with: inputs,
results, signals, queries, updates, heartbeat details, memo values and failures pass through it, so
the engine's database and its page show nothing readable. WHAT IT DOES NOT REACH stays readable by
the engine's design: workflow and activity ids, type names, task queues, memo keys, search
attributes, failure types and the reason given to a terminate. None of those may carry a person's
words.

A payload without this codec's mark is handed on as it is, so what was written before, or with the
switch off, is read by the same code.
"""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Sequence

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from temporalio.api.common.v1 import Payload
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.converter import (
    DataConverter,
    DefaultFailureConverterWithEncodedAttributes,
    PayloadCodec,
)

from beeverforge.memory import sealed

ENCODING = b"binary/bf1-sealed"
_USE = b"engine"

#: Read once per process, never per payload.
_KEY: bytes | None = None


def key(*, make: bool = True) -> bytes:
    """This process's key for the engine's payloads. RAISES `sealed.NoInstallationKey`, and no
    other key is ever used in its place."""
    global _KEY
    if _KEY is None:
        _KEY = sealed.derived(_USE, make=make)
    return _KEY


class EngineCodec(PayloadCodec):
    async def encode(self, payloads: Sequence[Payload]) -> list[Payload]:
        if not sealed.sealing_on():
            return list(payloads)
        cipher = AESGCM(key())
        out = []
        for payload in payloads:
            nonce = os.urandom(12)
            # the whole payload goes inside, its own metadata with it
            data = nonce + cipher.encrypt(nonce, payload.SerializeToString(), ENCODING)
            out.append(Payload(metadata={"encoding": ENCODING}, data=data))
        return out

    async def decode(self, payloads: Sequence[Payload]) -> list[Payload]:
        return [_opened(p) if p.metadata.get("encoding") == ENCODING else p for p in payloads]


def _opened(payload: Payload) -> Payload:
    nonce, sealed_bytes = payload.data[:12], payload.data[12:]
    try:
        plain = AESGCM(key(make=False)).decrypt(nonce, sealed_bytes, ENCODING)
    except (InvalidTag, ValueError):
        for former in sealed.derived_before(_USE):
            try:
                plain = AESGCM(former).decrypt(nonce, sealed_bytes, ENCODING)
                break
            except (InvalidTag, ValueError):
                continue
        else:
            raise sealed.NoInstallationKey(
                "a payload of the engine was sealed under another installation key than this "
                "process holds: every process that talks to the engine needs the same key and "
                "keys folder") from None
    return Payload.FromString(plain)


def data_converter() -> DataConverter:
    """The converter of every client of the factory. With the switch off it seals nothing, and a
    failure is written as it always was; what is sealed already is still read."""
    changes: dict = {"payload_codec": EngineCodec()}
    if sealed.sealing_on():
        # a failure's message and stack trace are not payloads until this moves them into one
        changes["failure_converter_class"] = DefaultFailureConverterWithEncodedAttributes
    return dataclasses.replace(pydantic_data_converter, **changes)
