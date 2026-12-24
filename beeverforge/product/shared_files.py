"""What a person shares becomes a product document ON THEIR WORD, and the card gets it (K3 of the
call of 2026-12-11; #1019, #1020, #1034).

WHAT IT REPLACES. A person attached the source package a card needed, and the role answered with a
procedure: "file it with 'File into the product' on the Documents tab … can you send #134 back from
its card page with this package as the instruction?" — a button the new panel does not have, a page
the person does not use, and two things the role could have done itself after their yes.

TWO ACTS, EACH STAGED FOR THE PERSON'S YES (`role.FILE_MARKER`, `role.INSTRUCT_MARKER`):

    file       `[[ARQUIVAR: <file> | <title> | <audience> ; … ; <card>]]` — the files the person
               says are official documents of the product, filed into the product's documents
               (`from_chat.file_attachment`, the one function behind every filing) with the title
               and audience the role proposed and their provenance — who shared each, when, in
               which conversation (`documents/provenance.py`) — and, with a card, CITED ON THE CARD
               through its door (`cite_on_card`): the card's body lists its material and its front
               matter names it (`relevant_docs`), so the start check and the builder see it, and a
               card held unchanged is not any more.
    instruct   `[[INSTRUIR: <card>; <instruction>]]` — the person's instruction written ON THE CARD
               AS THEIRS, through its door (`instruct_card`): the section the next run reads
               (`Instruction for the next attempt`), which lifts an unchanged hold; and the ask to
               the Tech Lead to queue it (`ask_to_queue`, the `product_ask_queue` row).

WHO MAY SAY YES (`confirm._may_say_yes`): a product admin; for `file`, the person who shared every
one of the files; for `instruct`, the card's own requester. Never a tab and never a button.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from beeverforge.product import card_text

log = logging.getLogger("beeverforge.product.shared_files")

#: How many files one act files: a handful a person names in a sentence.
MAX_FILES = 10
#: The audience words the act carries, in the role's languages, as the documents area spells them.
AUDIENCES = {"cliente": "client", "client": "client", "interno": "internal",
             "internal": "internal", "interna": "internal"}
#: The words in front of a card in the act's last part: "#134", "cartão #134", "card #134".
_CARD_PART = re.compile(r"^(?:cart[aã]o|card|para|for)?\s*(?P<ref>(?:[\w.-]+/[\w.-]+)?#\d+|"
                        r"[A-Z][A-Z0-9]+-\d+)$", re.IGNORECASE)
#: The section a card's material is listed under, written by this platform.
MATERIAL = "Material"
#: How long an instruction may be: a person's words, bounded where they are written.
INSTRUCTION_MAX = 4000


@dataclass(frozen=True)
class Written:
    """What an act on the card came to: `ok`, the sentence to say, or why not."""

    ok: bool
    said: str = ""
    why: str = ""


@dataclass(frozen=True)
class Filed:
    """One document filed from a conversation: where it is now, its title, who shared it, when."""

    path: str
    title: str = ""
    shared_by: str = ""
    shared_at: str = ""
    name: str = ""
    #: why the audience the person chose could not be set ("" when it was, or none was chosen): the
    #: file IS filed, but not readable by who they said, and the reply says so
    not_moved: str = ""


@dataclass
class Shared:
    """The files a person named, as they were sent here, and the names nobody sent here."""

    found: list[dict] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


# ── the act's words ────────────────────────────────────────────────────────────────────────────

def _parts(args: dict) -> list[str]:
    return [p.strip() for p in str((args or {}).get("files") or "").split(";") if p.strip()]


def card_of(args: dict) -> str:
    """The card the act files for — its number, bare — or "" for none."""
    from beeverforge.contracts.refs import canonical_ref

    for part in _parts(args):
        found = _CARD_PART.match(part)
        if found:
            return canonical_ref(found.group("ref")).lstrip("#")
    return ""


def files_of(args: dict) -> list[tuple[str, str, str]]:
    """`(name, title, audience)` for each file the act names — audience `client`, `internal`, or ""
    when the role named none — at most `MAX_FILES`; the names beyond it are `left_out`."""
    return _named(args)[:MAX_FILES]


def left_out(args: dict) -> list[str]:
    """The file names the act named beyond `MAX_FILES`, which `files_of` does not stage: said to
    the person, so a file never goes unfiled and unmentioned."""
    return [name for name, _t, _a in _named(args)[MAX_FILES:]]


def _named(args: dict) -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    for part in _parts(args):
        if _CARD_PART.match(part):
            continue
        name, _, rest = part.partition("|")
        title, _, audience = rest.partition("|")
        name = name.strip().strip("`'\"")
        if name:
            out.append((name, " ".join(title.split()),
                        AUDIENCES.get(audience.strip().lower(), "")))
    return out


# ── what was shared here, and by whom ──────────────────────────────────────────────────────────

def shared_here(project, conversation: str, names: list[str]) -> Shared:
    """The files `names` names, as they were sent IN THIS CONVERSATION — each `{id, name, shared_by,
    shared_at}` — and the names nobody sent here. A file of another conversation is never one of
    them: an id is not a key to somebody else's file (`attachments.find`)."""
    from beeverforge.memory import transcript
    from beeverforge.product import attachments
    from beeverforge.product.key import product_key

    key = product_key(project)
    listed = attachments.listed_in(key, conversation)
    who: dict[str, tuple[str, str]] = {}
    try:
        for row in transcript.rows_of(project, conversation):
            if str(row.get("role", "")) != "person":
                continue
            extra = row.get("extra") or {}
            for f in extra.get("attachments") or []:
                if isinstance(f, dict) and f.get("id"):
                    who[str(f["id"])] = (str(extra.get("actor") or ""), str(row.get("ts") or ""))
    except Exception as exc:  # noqa: BLE001 — the provenance is then the filer's word alone
        log.warning("BEEVERFORGE_SHARED_FILE_PROVENANCE_UNREAD conversation=%s (%s)",
                    conversation, str(exc)[:160])
    out = Shared()
    for name in names:
        hit = next((f for f in listed if f.get("name") == name), None)
        if hit is None:
            hit = next((f for f in listed if str(f.get("name", "")).lower() == name.lower()), None)
        if hit is None:
            out.missing.append(name)
            continue
        by, at = who.get(str(hit["id"]), ("", ""))
        out.found.append({"id": str(hit["id"]), "name": str(hit["name"]), "shared_by": by,
                          "shared_at": at, "filed": str(hit.get("filed") or "")})
    return out


# ── filing them, on the person's yes ───────────────────────────────────────────────────────────

def file_them(project, module, entry: dict, *, by: str) -> tuple[list[Filed], list[str]]:
    """File every file of the staged act `entry` into the product's documents: its title, its
    audience, its provenance. Returns what was filed and the sentence for each that was not."""
    from beeverforge.product import attachments, from_chat
    from beeverforge.product.key import product_key
    from beeverforge.product.voice import write_why

    key = product_key(project)
    conversation = str(entry.get("conversation") or "")
    filed: list[Filed] = []
    failed: list[str] = []
    for f in entry.get("files") or []:
        name = str(f.get("name") or "")
        found = attachments.find(key, conversation=conversation, ident=str(f.get("id") or ""))
        if found is None:
            log.warning("BEEVERFORGE_SHARED_FILE_GONE name=%s conversation=%s", name, conversation)
            failed.append(name)
            continue
        who = str(f.get("shared_by") or by)
        try:
            data = attachments.data_of(key, found)
            done = from_chat.file_attachment(module, project, key=key, conversation=conversation,
                                             found=found, data=data, by=who,
                                             filer=module.file_document, source="conversation")
            if not done.ok:
                log.warning("BEEVERFORGE_SHARED_FILE_NOT_FILED name=%s (%s)", name,
                            str(done.why)[:160])
                failed.append(name)
                continue
            path, not_moved = done.path, ""
            if f.get("audience") == "client":
                # the person who said yes is the actor; the one who uploaded just now chose who
                # reads it (`uploader`), a file filed earlier needs an admin's say
                moved = module.set_document_audience(path, "client", actor=by,
                                                     uploader=not done.already)
                if getattr(moved, "ok", False) and getattr(moved, "ref", ""):
                    path = moved.ref
                else:
                    not_moved = str(getattr(moved, "detail", "") or write_why(
                        "unmoved", language=getattr(project, "language", None)))
                    log.warning("BEEVERFORGE_SHARED_FILE_AUDIENCE_NOT_SET name=%s (%s)", name,
                                not_moved[:160])
        except Exception as exc:  # noqa: BLE001 — said for this file; the others go on
            log.warning("BEEVERFORGE_SHARED_FILE_NOT_FILED name=%s (%s)", name, str(exc)[:160])
            failed.append(name)
            continue
        _record_provenance(key, path, f, by=who, conversation=conversation, name=name,
                           already=done.already)
        filed.append(Filed(path=path, title=str(f.get("title") or ""), name=name, shared_by=who,
                           shared_at=str(f.get("shared_at") or ""), not_moved=not_moved))
    return filed, failed


def _record_provenance(key: str, path: str, f: dict, *, by: str, conversation: str, name: str,
                       already: bool) -> None:
    """Who brought `path`, when, and the title they agreed to. A file filed BEFORE keeps the line it
    has — its sharer and its time — and only gains the title: filing it again is not bringing it."""
    from beeverforge.product.documents import provenance

    title = str(f.get("title") or "")
    before = provenance.read(key).get(path) if already else None
    if before:
        provenance.record(key, path, by=str(before.get("by") or by),
                          source=str(before.get("source") or "conversation"),
                          thread=str(before.get("thread") or conversation),
                          name=str(before.get("name") or name), at=str(before.get("at") or ""),
                          title=title or str(before.get("title") or ""))
        return
    provenance.record(key, path, by=by, source="conversation", thread=conversation, name=name,
                      at=str(f.get("shared_at") or ""), title=title)


# ── the card's door ────────────────────────────────────────────────────────────────────────────

def _with_material(body: str, filed: list[Filed]) -> str:
    """`body` with the documents `filed` listed under its material section and named in its front
    matter (`relevant_docs`), each once."""
    from beeverforge.product.authoring import with_relevant_docs
    from beeverforge.product.module import _with_section

    paths = [f.path for f in filed]
    body = with_relevant_docs(body, paths)
    found = re.search(rf"^## {MATERIAL}\n(?P<lines>(?:(?!^## ).*\n?)*)", body, re.MULTILINE)
    lines = [ln for ln in (found.group("lines") if found else "").splitlines() if ln.strip()]
    for f in filed:
        if any(f"`{f.path}`" in ln for ln in lines):
            continue
        said = ", ".join(x for x in (f"shared by {f.shared_by}" if f.shared_by else "",
                                     f"on {f.shared_at[:10]}" if f.shared_at else "") if x)
        lines.append(f"- `{f.path}`" + (f" — {f.title}" if f.title else "")
                     + (f" ({said})" if said else ""))
    return _with_section(body, MATERIAL, f"## {MATERIAL}\n\n" + "\n".join(lines))


def _edited(project, card: str, *, by: str, rewrite, note: str) -> Written:
    """`card`'s body rewritten by `rewrite(body)` THROUGH ITS DOOR — an `edited` transition, the
    one that lifts an unchanged hold — with `note` on the card."""
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.product.voice import write_why

    language = getattr(project, "language", None)
    ref = canonical_ref(card)
    try:
        tracker = build_tracker(project)
        before = tracker.get_ticket(ref)
    except Exception as exc:  # noqa: BLE001 — said to the person, in the log by name
        log.warning("BEEVERFORGE_CARD_NOT_WRITTEN card=%s (%s)", ref, str(exc)[:160])
        return Written(ok=False, why=write_why("unread", card=ref, language=language))

    def act():
        try:
            read = getattr(before, "raw", "") or ""
            card_text.write(tracker, ref, read, rewrite(read))
        except Exception as exc:  # noqa: BLE001 — the door answers it, nothing is recorded
            log.warning("BEEVERFORGE_CARD_NOT_WRITTEN card=%s (%s)", ref, str(exc)[:160])
            return Written(ok=False, why=write_why("unwritten", card=ref, language=language))
        from beeverforge.product.board import forget_board

        forget_board(getattr(project, "name", ""))
        return None

    moved = transition(project, ref, CardEvent.EDITED, by=by, act=act, tracker=tracker,
                       facts={"note": note})
    if moved.answer is not None:
        return moved.answer
    if moved.refused:
        return Written(ok=False, why=moved.refused)
    return Written(ok=True)


def cite_on_card(project, card: str, filed: list[Filed], *, by: str) -> Written:
    """THE DOCUMENTS FILED FOR `card` ARE CITED ON IT, THROUGH ITS DOOR (K3): listed under its
    material section and named in its front matter, so the card's contract resolves, the start
    check sees them and its next run reads where they are."""
    from beeverforge.product.voice import material_cited_note

    if not filed:
        return Written(ok=True)
    note = material_cited_note(paths=[f.path for f in filed], who=by,
                               language=getattr(project, "language", None))
    return _edited(project, card, by=by, rewrite=lambda body: _with_material(body, filed),
                   note=note)


def instruct_card(project, card: str, text: str, *, by: str, conversation: str = "") -> Written:
    """THE PERSON'S INSTRUCTION, WRITTEN ON `card` AS THEIRS, THROUGH ITS DOOR (K3): the section
    its next run reads (`Instruction for the next attempt`), saying who gave it and when — an
    `edited` transition, which lifts a hold on a card unchanged since its last run."""
    from datetime import UTC, datetime

    from beeverforge.product.module import _with_the_instruction
    from beeverforge.product.voice import instruction_note, write_why

    # THE PERSON'S OWN WORDS, THEIR LINES KEPT (the live defect of 2026-12-12): a decision of nine
    # lines is nine lines on the card, never one flattened run, and nothing empty is ever written
    words = "\n".join(line.rstrip() for line in str(text or "").strip().splitlines()).strip()
    words = words[:INSTRUCTION_MAX]
    if not words:
        return Written(ok=False, why=write_why("empty", language=getattr(
            project, "language", None)))
    when = datetime.now(UTC).isoformat(timespec="minutes")
    said = f"{words}\n\n— {by}, {when[:16].replace('T', ' ')} UTC" + (
        " (in a conversation with the product owner role)" if conversation else "")
    note = instruction_note(who=by, words=words, language=getattr(project, "language", None))
    return _edited(project, card, by=by, rewrite=lambda body: _with_the_instruction(body, said),
                   note=note)


def ask_to_queue(project, card: str, *, by: str) -> Written:
    """ASK THE TECH LEAD TO QUEUE `card`, as `by` — the `product_ask_queue` row, whose answer is
    the Tech Lead's (queued, or why not), IN THE LANGUAGE `project` SPEAKS HERE: the row reads the
    project by name, and its answer is quoted whole inside the product owner's sentence, so an
    English reason sat in a Portuguese reply (2026-12-13). Never raises: what could not be asked is
    said."""
    from beeverforge import actions
    from beeverforge.actions.base import Actor
    from beeverforge.product.door import _run
    from beeverforge.product.voice import write_why

    language = getattr(project, "language", None)
    try:
        from beeverforge.policy.vocabulary import REQUESTER

        got = _run(actions.perform("product_ask_queue",
                                   by=Actor(id=by, via="product",
                                            roles=frozenset({REQUESTER})),
                                   project=getattr(project, "name", ""), card=f"#{card}",
                                   language=str(language or "")))
    except Exception as exc:  # noqa: BLE001 — said
        log.warning("BEEVERFORGE_ASK_TO_QUEUE_FAILED card=%s (%s)", card, str(exc)[:160])
        return Written(ok=False, why=write_why("unasked", language=language))
    data = getattr(got, "data", None) or {}
    said = str(data.get("said") or getattr(got, "message", "") or "")
    # THE ROW ANSWERED IS NOT THE CARD QUEUED: "not queued, and why" is an answer too, whose own
    # `ok` says it
    queued = bool(getattr(got, "ok", False)) and bool(data.get("ok", True))
    return Written(ok=queued, said=said, why="" if queued else said)


__all__ = ["AUDIENCES", "MATERIAL", "MAX_FILES", "Written", "Filed", "Shared", "ask_to_queue",
           "card_of", "cite_on_card", "file_them", "files_of", "instruct_card", "left_out",
           "shared_here"]
