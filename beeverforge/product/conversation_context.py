"""What a conversation touched, for the panel's context column.

Derived from the conversation's OWN records, with no store of its own:

  - the requirements and cards its turns name (`REQ-0007`, `#41`) and the ones its staged and
    confirmed acts name (the ask's text, its answer, and the number a requirement draft was staged
    under), resolved against the corpus and the board — a name that resolves to nothing is not
    listed;
  - the documents filed from files sent in it (`attachments.listed_in`, `filed`);
  - the needs-action conversation it is, and the open needs-action conversations about what it
    touched, only those the reader may read (`shared.may_read`);
  - the proposal waiting in it, as the socket tells it (`api.product_chat.staged_for`).

ACCESS IS THE CALLER'S, AND THE ACTS ARE THE READER'S: the row resolves the conversation under the
rule every product row uses (a private conversation is its person's alone), and the acts read are
those staged under the conversation's own key or this reader's — never another person's proposal in
a shared room. Every list is bounded; what could not be read is said in `gaps`, never left out.
"""

from __future__ import annotations

import json
import logging
import re

log = logging.getLogger("beeverforge.product.conversation_context")

#: What one read carries of each list, and how many pages of turns it reads.
MAX_ITEMS = 100
MAX_PAGES = 10

_REQUIREMENT = re.compile(r"\bREQ-0*(\d+)\b")
_CARD = re.compile(r"(?<![\w/&#])#(\d+)\b")


def _ref(number: str) -> str:
    text = str(number or "")
    return f"#{text}" if text.isdigit() else text


class _Named:
    """The requirement numbers and card refs found in some text, in the order first met."""

    def __init__(self) -> None:
        self.requirements: dict[int, None] = {}
        self.cards: dict[str, None] = {}

    def text(self, said: str) -> None:
        for n in _REQUIREMENT.findall(str(said or "")):
            self.requirements[int(n)] = None
        for n in _CARD.findall(str(said or "")):
            self.cards[n] = None


def _turns(project, conversation: str, named: _Named, gaps: list[str]) -> None:
    from beeverforge.memory import transcript

    before = ""
    try:
        for _ in range(MAX_PAGES):
            turns, before = transcript.page(project, thread=conversation, before=before)
            for turn in turns:
                named.text(getattr(turn, "text", ""))
            if not before:
                return
        gaps.append("only the latest turns of the conversation were read")
    except Exception as exc:  # noqa: BLE001 — said: a short list here is not "touched nothing"
        log.warning("BEEVERFORGE_CONTEXT_TURNS_UNREAD %s (%s)", getattr(project, "name", "?"),
                    str(exc)[:120])
        gaps.append("the conversation's turns could not be read")


def _acts(project, conversation: str, person: str, named: _Named, gaps: list[str]) -> None:
    """The staged and confirmed acts of this conversation that are this reader's to see."""
    from beeverforge.memory import messages
    from beeverforge.product.staging import key_for

    keys = {conversation, key_for(conversation, person)}
    try:
        asked = messages.asked(getattr(project, "name", "") or "")
    except Exception as exc:  # noqa: BLE001 — said, as above
        log.warning("BEEVERFORGE_CONTEXT_ACTS_UNREAD %s (%s)", getattr(project, "name", "?"),
                    str(exc)[:120])
        gaps.append("what was staged and confirmed here could not be read")
        return
    kept = 0
    for ask, settled in asked:
        if str(ask.token).partition("|")[0] not in keys:
            continue
        kept += 1
        named.text(ask.text)
        if settled is not None:
            named.text(settled.text)
        if ask.payload:
            try:
                entry = json.loads(ask.payload)
            except ValueError:
                continue
            if isinstance(entry, dict) and entry.get("kind") == "draft" and str(
                    entry.get("number") or "").isdigit():
                named.requirements[int(entry["number"])] = None
    _the_asks_it_left_out(project, keys, kept, gaps)


def _the_asks_it_left_out(project, keys: set[str], kept: int, gaps: list[str]) -> None:
    """`messages.asked` keeps the LATEST ask under each key, and the store is read to its last
    `READ_LAST` rows: an earlier draft staged in the same conversation, or one older than that, is
    not in the list - and a list that is short for that reason says so, it is not "touched
    nothing"."""
    from beeverforge.memory import messages
    from beeverforge.observability.query import records_of_kind

    try:
        history = messages.read(getattr(project, "name", "") or "")
        # ONE ROW MORE than `read` takes: a store of exactly that many had nothing left out
        cut = len(records_of_kind(getattr(project, "name", "") or "", messages.MESSAGE_KIND,
                                  limit=messages.READ_LAST + 1)) > messages.READ_LAST
    except Exception as exc:  # noqa: BLE001 - the acts were read; only the count is missing
        log.info("BEEVERFORGE_CONTEXT_ACTS_NOT_COUNTED %s (%s)", getattr(project, "name", "?"),
                 str(exc)[:120])
        return
    asks = sum(1 for m in history
               if m.kind == messages.ASKED and str(m.token).partition("|")[0] in keys)
    if asks > kept:
        gaps.append("only the latest staged act of the conversation is read; earlier ones are not")
    elif cut:
        gaps.append("only the newest staged acts of the product were read; older ones are not")


def _documents(project, key: str, conversation: str, gaps: list[str]) -> list[dict]:
    from beeverforge.product import attachments, documents_view

    out = []
    try:
        files = attachments.listed_in(key, conversation)
    except Exception as exc:  # noqa: BLE001 — said
        log.warning("BEEVERFORGE_CONTEXT_FILES_UNREAD %s (%s)", key, str(exc)[:120])
        gaps.append("the files sent in the conversation could not be read")
        return out
    for f in files:
        path = str(f.get("filed") or "")
        if not path:
            continue
        try:
            name = documents_view.name_of(project, path)
        except (OSError, ValueError):
            name = str(f.get("name") or path)
        out.append({"id": documents_view.doc_id(path), "name": name})
    return out[:MAX_ITEMS]


def _action_row(item) -> dict:
    about = item.about or {}
    return {"thread": item.key, "kind": about.get("kind", "decision"),
            "group": about.get("group", "now"), "requirement": str(about.get("requirement", "")),
            "card": str(about.get("card", "")), "settled": bool(about.get("settled_at"))}


def read(project, conversation: str, *, person: str, key: str, corpus, tickets, stages: dict,
         readable, staged, own=None, listed=None) -> dict:
    """What `conversation` touched, for `person`. `key` is the product's key; `corpus` and
    `tickets` (None for a board that could not be read) resolve what the records name; `readable`
    says whether a needs-action conversation may be read by this reader; `staged` is what waits
    in the conversation; `own` is the conversation's registration when it is a shared one;
    `listed` the product's shared conversations."""
    gaps: list[str] = []
    named = _Named()
    _turns(project, conversation, named, gaps)
    _acts(project, conversation, person, named, gaps)

    needs_action = []
    if own is not None and own.kind == "action":
        needs_action.append(_action_row(own))
        about = own.about or {}
        if str(about.get("requirement") or "").isdigit():
            named.requirements[int(about["requirement"])] = None
        for card in [about.get("card"), *(about.get("cards") or [])]:
            if card:
                named.cards[str(card).lstrip("#")] = None
    for item in listed or []:
        about = item.about or {}
        if item.kind != "action" or item.key == conversation or about.get("settled_at") \
                or not readable(item):
            continue
        mine = {str(n) for n in named.requirements}
        number = str(about.get("requirement") or "").strip()
        cards = {str(c).lstrip("#") for c in [about.get("card"), *(about.get("cards") or [])] if c}
        if (number.isdigit() and str(int(number)) in mine) or cards & set(named.cards):
            needs_action.append(_action_row(item))

    requirements = []
    for n in sorted(named.requirements):
        found = corpus.by_number(n) if corpus is not None else None
        if found is not None:
            requirements.append({"number": n, "title": str(found.title or ""),
                                 "status": str(found.status)})
    cards = []
    if tickets is None:
        gaps.append("the board could not be read, so the cards are not listed")
    else:
        by_ref = {str(t.number): t for t in tickets}
        for n in named.cards:
            t = by_ref.get(n)
            if t is not None:
                cards.append({"ref": _ref(t.number), "title": str(t.title or ""),
                              "stage": stages.get(t.column, "")})
    return {"requirements": requirements[:MAX_ITEMS], "cards": cards[:MAX_ITEMS],
            "documents": _documents(project, key, conversation, gaps),
            "needs_action": needs_action[:MAX_ITEMS], "staged": staged, "gaps": gaps}
