"""No field the model writes into the memory holds a name (review of #1097).

THE DISTILLER SCRUBBED THE SENTENCE AND NOT THE TOPIC. For each thing it learned the model writes a
`label`, a `topic` of a few words and one sentence. The sentence went through `distil.scrub`, the
label can only be one of a closed list, and the topic was stored as the model wrote it: "Ana's
estimate", from Ana's private conversation, went into a row with no expiry, into the index beside
it, and from there into the lines held in confidence that other people's turns are given.

WHAT IS PINNED: the topic is scrubbed of every name the product knows, as the sentence is; and
EVERY field of an entry that the model writes is checked, taken from the entry's own fields, so a
field added later is either the platform's (and named here as such) or scrubbed.
"""

# ruff: noqa: F811 — `home` and `project` are the memory test's fixtures, imported
from __future__ import annotations

import dataclasses
import json

import pytest

from beeverforge.memory import people
from beeverforge.product import remember
from beeverforge.product.remember import Remembered, Seen
from tests.test_the_po_remembers_everyone_and_keeps_a_confidence import (  # noqa: F401
    A_PRIVATE,
    ANA,
    NOW,
    _memory_rows,
    _Reads,
    _talk,
    home,
    project,
)

#: The fields of an entry the PLATFORM writes: ids, digests, the closed vocabulary of scopes,
#: kinds and origins, the time, and `by`, the raw id the row alone keeps for the guard. Every
#: other field of `people.Entry` is the model's words and must hold no name.
THE_PLATFORMS = {"id", "scope", "kind", "origin_kind", "person", "conversation", "ts", "by"}
THE_MODELS = {f.name for f in dataclasses.fields(people.Entry)} - THE_PLATFORMS


def _remembered(project, reading: Remembered) -> list[people.Entry]:
    remember.run(project, said=_talk(A_PRIVATE, ANA, 45), rememberer=_Reads(reading), now=NOW)
    return people.live(project)


def test_the_reviews_topic_is_stored_with_nobody_in_it(home, project):
    """Ana's private conversation, and the model answers with her name in the topic."""
    reading = Remembered(learned=[Seen(label="concern", topic="Ana's estimate",
                                       text="The estimate looks too low.")])

    [view] = _remembered(project, reading)

    assert view.text == "The estimate looks too low." and view.label == "concern"
    assert view.topic == "[a person]'s estimate", view.topic
    stored = [json.loads(data)["extra"] for _sk, _ticket, _expires, data in _memory_rows(home)]
    assert [row["topic"] for row in stored if row.get("topic")] == ["[a person]'s estimate"], (
        "the row that never expires holds the name")


@pytest.mark.parametrize("topic, name", [
    ("Ana's estimate", "ana"),            # the speaker, capitalised as a model writes her
    ("what boss wants", "boss"),          # a product admin
    ("eva on numbering", "eva"),          # an engineer
    ("ask ana@corp.example", "corp.example"),
    ("<@ana> pricing view", "ana"),
])
def test_a_topic_is_scrubbed_of_every_name_the_product_knows(topic, name, home, project):
    reading = Remembered(learned=[Seen(label="view", topic=topic, text="The numbering is odd.")])

    [view] = _remembered(project, reading)

    assert name not in view.topic.lower(), view.topic
    assert view.topic.strip(), "the topic is kept, with nobody in it"


def test_a_topic_with_no_name_is_kept_as_written(home, project):
    reading = Remembered(learned=[Seen(label="view", topic="invoice numbering",
                                       text="The numbering is odd.")])

    [view] = _remembered(project, reading)

    assert view.topic == "invoice numbering"


def test_no_field_the_model_writes_reaches_the_log_with_a_name_in_it(home, project):
    """Through the parser the model's answer goes through (`_list`, `_seen`), with a known name in
    EVERY value it may write, the label included."""
    lists = ("asked", "decided", "preference", "open", "promised", "product_decided")
    answer = {name: [f"Ana wants the {name} numbering changed"] for name in lists}
    answer["learned"] = [{"label": "Ana", "topic": "Ana's numbering",
                          "text": "Ana thinks the numbering is odd."}]
    assert set(Seen.model_fields) == {"label", "topic", "text"}, (
        "the model writes a new field about what it learned: scrub it, and add it to this answer")
    assert set(Remembered.model_fields) == {*lists, "learned", "nothing", "by", "error"}, (
        "the model writes a new list: scrub it, and add it to this answer")
    reading = Remembered(**{name: remember._list(answer[name]) for name in lists},
                         learned=remember._seen(answer["learned"]))

    entries = _remembered(project, reading)

    assert len(entries) == 7, "the four of the card and the three of the product"
    assert THE_MODELS == {"text", "label", "topic"}, (
        "an entry has a new field: name it the platform's above, or it is the model's and is "
        "checked below")
    named = [(e.kind, field, getattr(e, field)) for e in entries for field in sorted(THE_MODELS)
             if "ana" in str(getattr(e, field)).lower()]
    assert named == []
