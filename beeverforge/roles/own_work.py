"""WHAT THE ROLE PUTS IN FRONT OF A PERSON FOR THEIR YES, and what it keeps on their own card
(ADR-0061). The role writes its own work with no yes of the platform's in between."""

from __future__ import annotations


def keep_on_their_card(project, fact: str, kind: str, person: str, conversation: str):
    """A thing a person told about themselves, on their own card; None when nothing new was kept."""
    from beeverforge.memory import people
    from beeverforge.product.index.items import conversation_digest

    return people.add(project, scope=people.PERSON, kind=kind, text=fact,
                      origin_kind=people.PRIVATE, person=people.person_digest(conversation, person),
                      conversation=conversation_digest(conversation), by=person)
