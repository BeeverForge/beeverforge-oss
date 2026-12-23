"""What a person told about themselves, kept by a session's `remember`, goes with the conversation
they told it in.

The tool marked its entry with the short digest a person is kept under, and a deletion looks for
the digest a conversation is kept under: the entry outlived the conversation the person deleted,
and stayed on their card. Entries written before carry the short one, and go too.
"""

# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name
from __future__ import annotations

from beeverforge.memory import people
from beeverforge.product.index.items import conversation_digest
from beeverforge.product.speaker import sealed
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401

THEIRS = f"person:{ADMIN}"
ANOTHER = f"person:{ADMIN}~second"


def _kept(session) -> list[str]:
    return sorted(e.text for e in people.state(session.project).entries.values())


def _tells(session, fact: str, where: str) -> None:
    session.wrote(fact, conversation=where)
    said, refused = session.call(session.desk(conversation=where), "remember", kind="preference",
                                 fact=fact)
    assert not refused, said


def test_what_a_session_kept_goes_with_the_conversation_it_was_told_in(session):
    _tells(session, "They want short answers.", THEIRS)
    _tells(session, "They read on the phone.", ANOTHER)
    assert len(_kept(session)) == 2

    people.forget_conversation(session.project, THEIRS)

    assert _kept(session) == ["They read on the phone."]


def test_it_is_kept_under_the_digest_a_conversation_is_kept_under(session):
    _tells(session, "They want short answers.", THEIRS)

    [entry] = people.state(session.project).entries.values()
    assert entry.conversation == conversation_digest(THEIRS) != sealed(THEIRS)


def test_an_entry_written_with_the_short_digest_goes_too(session):
    for where, fact in ((THEIRS, "They want short answers."), (ANOTHER, "They read on the phone.")):
        assert people.add(session.project, scope=people.PERSON, kind="preference", text=fact,
                          origin_kind=people.PRIVATE, person=people.person_digest(where, ADMIN),
                          conversation=sealed(where), by=ADMIN)

    people.forget_conversation(session.project, THEIRS)

    assert _kept(session) == ["They read on the phone."]
