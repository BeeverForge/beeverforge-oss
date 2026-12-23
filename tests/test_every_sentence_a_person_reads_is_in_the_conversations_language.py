# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.memory import transcript

ANA, OTHER = "ana-asked-77", "bruno-other-42"


PRIVATE, ROOM = f"person:{ANA}", "books"


#: What the person said in their conversation, in European Portuguese, and in English.
PT = "Olá, queria que o ecrã mostrasse quando chegou o último ficheiro. Podes fazer isso?"


EN = "Hello, I would like the list to show when the last import was. Could you do that?"


#: Fragments only an English sentence of the platform holds.
ENGLISH = ("I ", " the ", " is ", " and ", " you ", " not ", " it ", "it's", " was ", " were ")


def _project(**more) -> Project:
    return Project(**{**dict(
        name=ROOM, repo_path="/t", language="en", tracker=ProviderRef(kind="github", repo="a/b"),
        forge=ProviderRef(kind="github", repo="a/b"),
        product=ProductConfig(docs_repo="a/docs", channel_id=ROOM, admins=[ANA],
                              agent_name="Nina")), **more})


def _said_before(text: str, conversation: str = PRIVATE) -> None:
    """The person's own message, in the conversation's record."""
    assert transcript.record(_project(), thread=conversation, role="person", text=text, actor=ANA)


def _portuguese(text: str, *quoted: str) -> None:
    """`text` has no English sentence in it once what it QUOTES (titles, names) is taken out."""
    bare = text
    for q in quoted:
        bare = bare.replace(q, "«»")
    assert bare.strip(), "nothing was said"
    for word in ENGLISH:
        assert word not in f" {bare} ", (word, text)


class _Card(SimpleNamespace):
    """A card in the backlog, as the Tech Lead's world reads it."""


def _asked_to_queue(monkeypatch, *, language: str = "pt-PT", door=None, moves: bool = True) -> str:
    """The real Tech Lead's answer (`techlead_asks._queue`) over the live world, whose start check
    passes, whose door answers `door`, and whose card's door takes the move or not."""
    import asyncio

    from beeverforge.actions import catalog
    from beeverforge.product import techlead_asks
    from beeverforge.runtime import ready
    from beeverforge.techlead import sight

    card = _Card(id="41", title="T500", raw="", depends_on=[], labels=[])
    world = catalog._LiveWorld(_project(), SimpleNamespace(get_ticket=lambda ref: card), None,
                               SimpleNamespace(id=ANA, via="product"), language=language)
    monkeypatch.setattr(world, "stage_of", lambda ref: "backlog")
    monkeypatch.setattr(world, "unchanged", lambda c: "")
    monkeypatch.setattr(sight, "queue", lambda project, tracker=None: SimpleNamespace(
        cards=[], places={}, column=[], why=""))

    def _judge(project, cards, judged, **_k):
        judged.add("41")
        return {"41": None}, True

    monkeypatch.setattr(sight, "judge", _judge)
    monkeypatch.setattr(ready, "before_the_lane", lambda project, ref, by: door or
                        SimpleNamespace(ok=True, could_not_run="", said="", kind=""))

    async def _perform(name, **_k):
        return SimpleNamespace(ok=moves, message="the board did not take the move of the card")

    monkeypatch.setattr("beeverforge.actions.perform", _perform)
    return asyncio.run(techlead_asks._queue(world, "41"))["said"]
