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

WHATEVER SPEAKS TO A PERSON OUTSIDE A TURN IS HELD THE SAME WAY (2026-12-13): the breakdown's
worker, a clicked yes, what the platform says by itself in a conversation. A reason composed in the
project's language was framed by a sentence in the conversation's, so one sentence read in two.
`speaking_in` makes the copy, `of_the_conversation` says in which language.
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


#: What a CLICKED yes is recorded as in the conversation, whatever its language
#: (`confirm.answer_staged`): the platform's word for the click, so it is no evidence of what its
#: person writes.
CLICKED_YES = "sim"


def _leans(project) -> bool:
    """Whether a message is read for the one language it has any evidence of (`spoken.leaning`):
    for a project whose conversations are sessions, where a reply is held against the language
    their message is in. A classic project's turns are read as they always were."""
    return str(getattr(getattr(project, "product", None), "conversation", "") or "") == "session"


def _said_before(project, conversation: str, *, room: str = "") -> list[str]:
    """What people wrote in `conversation` (and in its `room`), newest first, a clicked yes left out
    when anything else was said. [] when the record cannot be read, said in the log."""
    try:
        from beeverforge.memory import transcript

        turns = transcript.recent(project, thread=conversation, channel=room)
        said = [t.text for t in reversed(turns) if t.role == "person"]
        return ([t for t in said if t.strip() != CLICKED_YES] or said)[:_EARLIER]
    except Exception as exc:  # noqa: BLE001 — the language falls back to the project's
        log.warning("BEEVERFORGE_PRODUCT_LANGUAGE_UNREAD project=%s — could not read the "
                    "conversation to find its language (%s)", getattr(project, "name", "?"),
                    str(exc)[:160])
        return []


def _theirs(project, speaker: str, conversation: str) -> list[str]:
    """What `speaker` wrote in their OTHER conversations of this product, newest first, a clicked
    yes left out — what says their language when this conversation does not. [] when the record
    cannot be read, said in the log."""
    try:
        from beeverforge.memory import transcript

        said = transcript.said_by(project, speaker, besides=conversation, limit=_EARLIER)
        return [t for t in said if t.strip() != CLICKED_YES]
    except Exception as exc:  # noqa: BLE001 — the language falls back to the project's
        log.warning("BEEVERFORGE_PRODUCT_LANGUAGE_UNREAD project=%s — could not read the person's "
                    "other conversations to find their language (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
        return []


def of_the_conversation(project, conversation: str) -> str:
    """The language the platform speaks in `conversation` when it answers no message of it — an
    announcement, a clicked yes, a reason composed by a worker: what its people were last writing
    in, the project's when nothing was said or nothing says. Never raises.

    The last message is read as a message and the earlier ones as what came before it, so one bare
    word of another language changes nothing here either (`spoken.speaking`)."""
    declared = recorded(project)
    said = _said_before(project, conversation) if str(conversation or "").strip() else []
    if not said:
        return declared
    return spoken.heard(said[0], before=said[1:], project=declared, lean=_leans(project),
                        portuguese=installation_portuguese(project)) or declared or "en"


def of_the_turn(project, message) -> str:
    """The language a reply to `message` is in (`language.spoken.speaking`): what its words say,
    else what the conversation was speaking, else WHAT ITS PERSON LAST WROTE IN — their other
    conversations of this product — and the project's only when none of it says. The earlier
    messages are read only when this one does not say. Never raises.

    SEEN ON A TEST PRODUCT: a Portuguese command the reader could not tell opened a new
    conversation, which had nothing before it, and was answered in the project's English; the same
    person had written Portuguese in every conversation before."""
    return of_their_words(project, message) or recorded(project) or "en"


def of_their_words(project, message) -> str:
    """`of_the_turn`, and "" when none of what this person wrote says it: the project's language is
    then what the platform speaks, and is said of nobody's message. Never raises."""
    declared = recorded(project)
    text = getattr(message, "text", "") or ""
    plain = installation_portuguese(project)
    found = spoken.read(text)
    # A PORTUGUESE THAT NAMES NO VARIANT (`pt`) TAKES THE CONVERSATION'S, as `speaking` promises:
    # only a message that is clear alone skips the history
    lean = _leans(project)
    if found is not None and found != "pt":
        return spoken.heard(text, project=declared, portuguese=plain, lean=lean) or ""
    earlier = _said_before(project, message.conversation, room=message.room)
    if not any(spoken.read(said) or (lean and spoken.leaning(said)) for said in earlier):
        earlier = earlier + _theirs(project, getattr(message, "speaker", "") or "",
                                    message.conversation)
    return spoken.heard(text, before=earlier, project=declared, portuguese=plain, lean=lean) or ""


def speaking_in(project, language: str | None):
    """`project` as it speaks `language` to a person, still recording in its own: a copy whose
    `language` is that one and whose `recorded_language` is the declared one. The same object when
    it speaks that language already, when none is named, or when it cannot be copied (a stand-in a
    test hands over)."""
    if not language or language == getattr(project, "language", None) \
            or not hasattr(project, "model_copy"):
        return project
    return project.model_copy(update={"language": language,
                                      "recorded_language": recorded(project)})


def held_in(project, message, module=None):
    """`(project, module)` for a turn: the project as it speaks to THIS message, and the module
    told so. The same objects when the language is the project's, or when the project cannot be
    copied (a stand-in a test hands over)."""
    return _told(project, of_the_turn(project, message), module)


def held_where(project, conversation: str, module=None):
    """`held_in`, for what is said in `conversation` without a message to answer: a clicked yes or
    no (`confirm.answer_staged`)."""
    return _told(project, of_the_conversation(project, conversation), module)


def _told(project, language: str, module):
    """`(project, module)`, both speaking `language` — the ones handed here when nothing said
    another than the project's own: a project somebody already held stays as they held it."""
    seen = project if language == recorded(project) else speaking_in(project, language)
    if seen is project:
        return project, module
    if module is not None:
        try:
            module.project = seen
        except Exception as exc:  # noqa: BLE001 — a module that cannot be told keeps its own
            log.warning("BEEVERFORGE_PRODUCT_LANGUAGE_NOT_TOLD project=%s — the module kept the "
                        "project's language (%s)", getattr(project, "name", "?"), str(exc)[:160])
    return seen, module
