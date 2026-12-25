"""For a test that stands in for one of the conversation's activities: what the activity was
handed, opened with the conversation's key as the worker's own opens it (ADR-0070)."""

from __future__ import annotations

from beeverforge.memory import sealed
from beeverforge.product import engine_words


def opened(inp):
    """A `TurnInput` or an `OverheardInput` with what was said readable."""
    product = getattr(inp, "product", None)
    if product is None:
        from beeverforge.registry import ProjectRegistry

        product = ProjectRegistry().get(inp.project)
    opener = sealed.Opener(product, inp.conversation)
    update = {"text": engine_words.open_text(opener, inp.text)}
    if getattr(inp, "attachments", None):
        update["attachments"] = engine_words.open_attachments(opener, inp.attachments)
    return inp.model_copy(update=update)


def said_back(product: str, conversation: str, replies: list[dict]) -> list[str]:
    """The texts of the replies a conversation's own query answered with."""
    opener = sealed.Opener(product, conversation)
    return [r["text"] for r in engine_words.open_replies(opener, replies)]
