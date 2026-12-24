"""A card whose title or record asks for a design record is delivered into the product's
documents; a card that only mentions one stays code."""

from __future__ import annotations

import pytest

from beeverforge.contracts.ticket import Ticket
from beeverforge.product import delivery


def _card(title, **more):
    return Ticket(id="#1", title=title, objective="Decide how we cache.", repo="x/y", **more)


def _kind(card):
    return delivery.delivery_of(card, context=True, records_dir="design-records").kind


@pytest.mark.parametrize("title", [
    "ADR for the cache", "[API] ADR for the cache", "ADR - the cache",
    "REQ-0025: ADR for the cache", "REQ-0025 — Design record: the cache",
    "ADR para o cache", "Design record ADR-0006: how we cache",
])
def test_a_title_that_is_the_records_own_is_documents(title):
    assert _kind(_card(title)) == delivery.DOCUMENTS


@pytest.mark.parametrize("title", [
    "Implement the ADR for the cache", "ADR-0006 is not applied to the cache",
    "REQ-0025: Show the ADR list", "REQ-0025: ADR-0006 is not applied to the cache",
    "ADRs for the team are missing from the search", "ADR page: add a filter",
    "ADR on the board renders broken", "Design record page: add a filter",
])
def test_a_card_that_mentions_a_record_stays_code(title):
    assert _kind(_card(title)) == delivery.CODE


@pytest.mark.parametrize("title", [
    "Design record for the price cache: how long", "Registro de design para o cache: quanto tempo",
    "ADR-0006: how we cache", "REQ-0025: ADR-0006: how we cache",
])
def test_a_draft_so_titled_is_still_the_records_own(title):
    assert delivery.asks_for_a_record(title)


def test_the_path_the_card_declares_for_its_document_is_read():
    card = _card("The cache", deliverable_path="design-records/0007-the-cache.md")
    assert _kind(card) == delivery.DOCUMENTS


def test_with_the_documents_unreadable_the_card_is_not_built_as_code():
    with pytest.raises(delivery.Undecided):
        delivery.delivery_of(_card("ADR for the cache"), context=True, records_dir="",
                             unread="the repository did not answer")
