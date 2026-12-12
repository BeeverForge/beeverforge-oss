"""The language of a turn: what the person is answered in, and what the record is written in
(#1028).

A project declares ONE language, and it used to be both. It is two things. What is RECORDED
(requirements, cards, decisions) stays in the project's language, so the team reads one language in
its repository; what the person is ANSWERED in is the language of the message they wrote, the
model's
words and the sentences the platform adds alike.

THE PLATFORM'S SENTENCES READ `project.language` in a hundred places, so a turn is held with a COPY
of the project whose `language` is the person's and whose `recorded_language` is the declared one.
The few places that write a record read `recorded`, and nothing else changes.
"""

from __future__ import annotations

import logging
import os

from beeverforge.language import spoken

log = logging.getLogger("beeverforge.product.language")

#: How many of the person's earlier messages are read to find the language they were speaking
#: when this one ("sim", "ok", a number) does not say
_EARLIER = 6


def recorded(project) -> str:
    """The language what is written down is in: the project's own, however the turn speaks."""
    return (getattr(project, "recorded_language", "") or getattr(project, "language", "") or "")


#: The environment's word for which Portuguese this installation speaks, below the project's own
PORTUGUESE_ENV = "BEEVERFORGE_PORTUGUESE"


def installation_portuguese(project) -> str:
    """`pt-PT` or `pt-BR` when the project (`portuguese:`) or else the environment
    (`BEEVERFORGE_PORTUGUESE`) says which Portuguese a plain one is, "" when neither does. A
    value that names neither variant is said in the log and ignored: a typo must not decide."""
    named = str(getattr(project, "portuguese", "") or "")
    if named:
        return named
    raw = os.environ.get(PORTUGUESE_ENV, "").strip()
    chosen = {"pt-pt": "pt-PT", "pt-br": "pt-BR"}.get(raw.replace("_", "-").casefold(), "")
    if raw and not chosen:
        log.warning("BEEVERFORGE_PORTUGUESE_IGNORED %s=%r — it is pt-PT or pt-BR; a plain "
                    "Portuguese keeps the default", PORTUGUESE_ENV, raw[:40])
    return chosen


def of_the_turn(project, message) -> str:
    """The language a reply to `message` is in (`language.spoken.speaking`), the project's when
    nothing says; the conversation's earlier messages from the person are read only when this one
    does not say. Never raises."""
    declared = recorded(project)
    text = getattr(message, "text", "") or ""
    plain = installation_portuguese(project)
    found = spoken.read(text)
    # A PORTUGUESE THAT NAMES NO VARIANT (`pt`) TAKES THE CONVERSATION'S, as `speaking` promises:
    # only a message that is clear alone skips the history
    if found is not None and found != "pt":
        return spoken.speaking(text, project=declared, portuguese=plain)
    earlier: list[str] = []
    try:
        from beeverforge.memory import transcript

        turns = transcript.recent(project, thread=message.conversation, channel=message.room)
        earlier = [t.text for t in reversed(turns) if t.role == "person"][:_EARLIER]
    except Exception as exc:  # noqa: BLE001 — the language falls back to the project's
        log.warning("BEEVERFORGE_PRODUCT_LANGUAGE_UNREAD project=%s — could not read the "
                    "conversation to find its language (%s)", getattr(project, "name", "?"),
                    str(exc)[:160])
    return spoken.speaking(text, before=earlier, project=declared, portuguese=plain)


def held_in(project, message, module=None):
    """`(project, module)` for a turn: the project as it speaks to THIS message, and the module
    told so. The same objects when the language is the project's, or when the project cannot be
    copied (a stand-in a test hands over)."""
    declared = recorded(project)
    language = of_the_turn(project, message)
    if language == declared or not hasattr(project, "model_copy"):
        return project, module
    seen = project.model_copy(update={"language": language, "recorded_language": declared})
    if module is not None:
        try:
            module.project = seen
        except Exception as exc:  # noqa: BLE001 — a module that cannot be told keeps its own
            log.warning("BEEVERFORGE_PRODUCT_LANGUAGE_NOT_TOLD project=%s — the module kept the "
                        "project's language (%s)", getattr(project, "name", "?"), str(exc)[:160])
    return seen, module
