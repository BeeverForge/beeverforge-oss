"""What a person said and what the role answered, as they cross the durable engine (ADR-0070).

Sealed with their conversation's key where they enter (the door, the activity that answers) and
opened where they are used (an activity, the reader of the conversation). A conversation that is
deleted loses its key, so what the engine's history holds of it opens nowhere.

THE CONVERSATION WORKFLOW HANDLES THEM WITHOUT OPENING THEM, and reads the strings it is handed in
three ways, which the sealed form keeps true:
- it asks whether a text says anything (`.strip()`): text that says nothing is left as it is;
- it joins one speaker's messages with a blank line: each part is opened on its own;
- it keeps the first `HEARD_CHARS` of a message for the room to see live: a long message is sealed
  in two parts, the first of which fits there whole.
"""

from __future__ import annotations

import json
import logging
import re

from beeverforge.memory import sealed

log = logging.getLogger("beeverforge.product.engine_words")

TEXT = "engine.text"
ATTACHMENT = "engine.attachment"
REPLY = "engine.reply"
PARTIAL = "engine.partial"

#: The most bytes of text whose sealed form is within `conversation.HEARD_CHARS`.
HEAD_BYTES = 2969
_JOIN, _PART = "\n\n", "."
_TOKEN = r"bf1:[A-Za-z0-9+/]+={0,2}"
_PARTS = re.compile(rf"{_TOKEN}(?:\.{_TOKEN})*")
#: What a reply says of itself that is not words: what the workflow and the door read it by.
_PLAIN = ("kind", "addressed_to", "in_reply_to", "conversation", "took_s")


def seal_text(project, conversation: str, text: str) -> str:
    if not text.strip():
        return text
    if not sealed.sealing_on():
        return sealed.ESCAPE + text if _PARTS.fullmatch(text) else \
            sealed.seal(project, conversation, text, place=TEXT)
    head = text[:HEAD_BYTES]
    while len(head.encode("utf-8", "surrogatepass")) > HEAD_BYTES:
        head = head[:-1]
    return _PART.join(sealed.seal(project, conversation, part, place=TEXT)
                      for part in (head, text[len(head):]) if part)


def open_text(opener: sealed.Opener, value: str) -> str:
    """The words of `value`: one message, or several the workflow joined. A message whose key is
    gone is left out; RAISES `sealed.Unopenable` when none of them opens."""
    said, gone = [], None
    for piece in value.split(_JOIN):
        try:
            if _PARTS.fullmatch(piece):
                said.append("".join(opener.text(t, place=TEXT) for t in piece.split(_PART)))
            else:
                said.append(opener.text(piece, place=TEXT))
        except sealed.Unopenable as exc:
            gone = exc
    if gone is not None and not said:
        raise gone
    return _JOIN.join(said)


def open_cut_text(opener: sealed.Opener, value: str) -> str:
    """`open_text` for the copy the workflow cut: the part that was cut short is not there."""
    if not value.startswith(sealed.PREFIX):
        return opener.text(value, place=TEXT)
    first, *rest = value.split(_PART)
    said = opener.text(first, place=TEXT)
    for part in rest:
        try:
            opened = opener.text(part, place=TEXT)
        except sealed.Unopenable:
            break
        if opened == part:  # too short a piece to be a sealed one: what was left of it
            break
        said += opened
    return said


def seal_attachments(project, conversation: str, files) -> list[dict]:
    """The files of a message, their names sealed."""
    return [{**f, "name": sealed.seal(project, conversation, str(f["name"]), place=ATTACHMENT)}
            if f.get("name") else dict(f) for f in files or ()]


def open_attachments(opener: sealed.Opener, files) -> list[dict]:
    return [{**f, "name": opener.text(f["name"], place=ATTACHMENT)} if f.get("name")
            else dict(f) for f in files or ()]


def seal_replies(project, conversation: str, replies: list[dict]) -> list[dict]:
    """Dumped `Reply`s with everything that says something in one sealed value."""
    if not sealed.sealing_on():
        return list(replies)
    out = []
    for reply in replies:
        words = {k: v for k, v in reply.items() if k not in _PLAIN}
        out.append({**{k: v for k, v in reply.items() if k in _PLAIN},
                    "sealed": sealed.seal(project, conversation, json.dumps(words),
                                          place=REPLY)})
    return out


def open_replies(opener: sealed.Opener, replies) -> list[dict]:
    """The dumped `Reply`s as they were; one whose key is gone is not there."""
    out = []
    for reply in replies or ():
        if "sealed" not in reply:
            out.append(dict(reply))
            continue
        try:
            words = json.loads(opener.text(reply["sealed"], place=REPLY))
        except sealed.Unopenable as exc:
            log.info("a reply of a conversation is not there (%s)", exc)
            continue
        out.append({**{k: v for k, v in reply.items() if k != "sealed"}, **words})
    return out


def open_watched(got: dict, product: str, conversation: str) -> dict:
    """What `ConversationWorkflow.watch` answered, opened for whoever shows the conversation. What
    cannot be opened because the conversation was deleted is left out."""
    opener = sealed.Opener(product, conversation)
    entries = []
    for entry in got.get("entries") or []:
        if entry.get("type") != "said":
            entries.append({**entry, "replies": open_replies(opener, entry.get("replies"))})
            continue
        try:
            said = {**entry, "text": open_cut_text(opener, str(entry.get("text") or ""))}
            if entry.get("attachments"):
                said["attachments"] = open_attachments(opener, entry["attachments"])
        except sealed.Unopenable:
            continue
        entries.append(said)
    presence = dict(got.get("presence") or {})
    if partial := presence.get("partial"):
        try:
            presence["partial"] = {**partial,
                                   "text": opener.text(partial.get("text"), place=PARTIAL)}
        except sealed.Unopenable:
            del presence["partial"]
    return {**got, "entries": entries, "presence": presence}
