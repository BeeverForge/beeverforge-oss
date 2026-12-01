"""Without a knowledge source switched on, the product role reads and is asked exactly what it was
before the knowledge-source axis existed: the facts pack and the four prompts are, byte for byte,
the ones recorded under `tests/fixtures/the_product_role_as_recorded/` (ADR-0052 D15).

WHY RECORDED, AND NOT COMPARED WITH A RUN THAT PATCHES THE STEP OUT. A comparison inside one run
holds only what the patch takes out: a change that alters the pack or a prompt for everyone, and
the step with it, passes it. The files were written by the core before the axis was added
(2026-12-01, on the `main` the axis was built on), so this test says what that change must never
alter: the pack of a turn (every file, its manifest among them), the prompts of an answer, a
draft, a breakdown into issues and a survey, and the registry the platform writes for a project
that never named the source (a user's file: off, it gains no key).

WHAT "OFF" IS. `BEEVERFORGE_KNOWLEDGE_SOURCE` unset, empty, `none`, or ` NONE `; the service's
address, its time bound and a project's own token configured, with the row itself not named; and
the row on for the deployment with this product not bound to it (no `product.knowledge`). Under
every one of them no HTTP request leaves this process: a transport that fails on any request is in
place, and it is never called.

WHEN A CHANGE MEANS TO ALTER THE PACK OR A PROMPT FOR EVERYONE, it records the files again — run
this file with `RECORD_THE_PRODUCT_ROLE_AS_IT_IS=1` — and the files' diff is read in its review
beside the change. A change to the knowledge source alone never needs to.
"""

from __future__ import annotations

import os

import httpx
import pytest

from tests.the_product_role_as_recorded import (
    TOKEN,
    TOKEN_ENV,
    record,
    recorded,
    same,
    the_pack,
    the_prompts,
    the_registry,
)

#: Set to `1` to write the recorded files again from this tree (see the module's docstring).
RECORD = "RECORD_THE_PRODUCT_ROLE_AS_IT_IS"

#: Every way the knowledge source is off for the fixture's product: what each sets in the
#: environment, and the product's `product.knowledge` section (None: the fixture's own, which names
#: its token; {}: none at all).
OFF = {
    "unset": ({}, None),
    "empty": ({"BEEVERFORGE_KNOWLEDGE_SOURCE": ""}, None),
    "none": ({"BEEVERFORGE_KNOWLEDGE_SOURCE": "none"}, None),
    "NONE, spaced": ({"BEEVERFORGE_KNOWLEDGE_SOURCE": " NONE "}, None),
    "everything but the row": ({"BEEVERFORGE_KNOWLEDGE_URL": "https://knowledge.example",
                                "BEEVERFORGE_KNOWLEDGE_TIMEOUT_SECONDS": "8",
                                TOKEN_ENV: TOKEN}, None),
    # AN ACCOUNT MAY BIND SOME OF ITS PRODUCTS AND NOT OTHERS: the row on for the deployment, and
    # this product not bound to it — no `product.knowledge` — is the core as it was for this product
    "the row on, this product not bound": ({"BEEVERFORGE_KNOWLEDGE_SOURCE": "beeverforge-knowledge",
                                            "BEEVERFORGE_KNOWLEDGE_URL": "https://knowledge.example",
                                            "BEEVERFORGE_KNOWLEDGE_TIMEOUT_SECONDS": "8",
                                            TOKEN_ENV: TOKEN}, {}),
}


@pytest.fixture
def no_request_leaves(monkeypatch):
    """A transport that fails on any request, in place of httpx's own: the list of what was asked
    stays empty, or the request fails the test where it was made."""
    sent: list[str] = []

    def refuse(self, request):
        sent.append(str(request.url))
        raise AssertionError(f"a request left this process while the add-on is off: {request.url}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    return sent


@pytest.mark.parametrize("how", sorted(OFF))
def test_off_the_pack_and_the_prompts_are_the_recorded_ones(how, tmp_path, monkeypatch,
                                                            no_request_leaves):
    settings, knowledge = OFF[how]
    for name, value in settings.items():
        monkeypatch.setenv(name, value)

    now = {**the_pack(tmp_path / "pack", knowledge=knowledge),
           **the_prompts(tmp_path / "prompts", knowledge=knowledge),
           **the_registry(tmp_path / "registry")}

    if os.environ.get(RECORD) == "1" and how == "unset":
        record(now)
    same(now, recorded())
    assert no_request_leaves == []
    for body in now.values():
        assert TOKEN.encode() not in body
