"""The product module's front door — what a Slack listener, an activity or the panel calls.

Everything below it is testable in isolation (the reconciliation is pure, the corpus is files, the
role is one `ask()`); this is the layer that says WHO may do WHAT, and turns "unavailable" into a
sentence rather than an exception.

AUTHORITY (ADR-0019 §5). Two questions, and only the second is about a person:

    is the module available for this project?      the reconciliation in config.py
    may THIS person make it act?                   `may_act`, over the project's allowlist

Reading is open to the channel, as it is for the tech-lead (ADR-0016): asking what the product
already promises is not a privileged operation. Writing is not. An empty allowlist means nobody can
act — the safe default, so enabling the module never silently hands out authoring rights.

WHAT WRITES WITHOUT ASKING `may_act` ALONE, AND ON WHOSE AUTHORITY. Eleven methods here, and one
function beside them, change a client's board or their documentation without the gate alone
deciding. They are LISTED, rather than left to be found by reading all of them, because a deliberate
exception nobody wrote down is indistinguishable from a forgotten one — the reason the tracker
contract declares `link_child` and `children_of` in the same breath as the rule they are exempt
from.

    file_defect · file_ticket ·           THE YES IS ONE LAYER UP. The channel stages the act,
    note_fact · baseline
                                          checks `may_act`, and only then calls these; the
                                          conversation holds the confirmation and is the record of
                                          it. They are the pen, never the judgement.

    record_answer                         THE PERSON ALREADY SPOKE, ON THE FACTORY'S OWN CARD.
                                          The sweep records what the requester answered to a
                                          question the factory asked them there (ADR-0048 §6):
                                          provenance, not authorisation — `said_by` is the card's
                                          author, verbatim, and the requester of a card is on no
                                          product allowlist. It writes nothing the person did not
                                          write, and only where the factory said it would.

    repoint_orphans                       NOBODY IS ASKED AT ALL — hourly, `actor=""`, no staged
                                          proposal, no person in the loop. It is safe only inside a
                                          boundary that must never widen: it changes nothing a card
                                          says must be TRUE, only which requirement the card CITES,
                                          and only onto the successor the corpus itself names. That
                                          repairs a pointer this platform wrote and can prove is
                                          stale. Re-deriving criteria from the new text decides
                                          what gets BUILT, so it goes through `align_card` behind a
                                          confirmation. The boundary is held by a test, not by this
                                          paragraph (tests/test_card_maintenance.py).

    new_text.hold_the_behind              NOBODY IS ASKED EITHER, and it only STOPS a card: one not
                                          started that was written from a text its requirement no
                                          longer has is marked so, pinned to the one that stands,
                                          and does not start until it is written again. What it
                                          asks is left as it is.

    record_distillate                     NOBODY IS ASKED, AND NOTHING IS DECIDED (#269 slice 3,
                                          ADR-0053 D4). What a conversation that went quiet agreed,
                                          asked and decided, as a model read it, written once per
                                          span under `conversations/` in the context repository,
                                          naming nobody. It is evidence the role cites with its
                                          date, never a requirement, a decision or a fact — those
                                          stay a person's confirmation (D14) — and it writes only
                                          a file of its own, never one a person wrote.

    withdraw_card                         ASKS `may_act`, AND TWO MORE (#384). A card closed or
                                          removed from the card itself may also be dropped by the
                                          person who asked for it — the card's own requester — or
                                          by an operator the calling row vouches for. Nothing else
                                          widens: the stage gate stays with the rows, and edits
                                          stay the product owner's, in the conversation (#150).

    propose (`on_own_behalf`)             A PERSON RECORDING THEIR OWN REQUEST (#1012, ADR-0047 §1
                                          amended). The requester's yes on the draft they were
                                          shown writes it as `proposed`: text that promises nothing.
                                          Only the executor sets it, after `not_theirs` said the
                                          proposal is theirs; `accept` keeps asking `may_act`.

    accept_manual_verify                  THE REQUESTER'S OWN ANSWER (flow v2 S3). A card with
                                          a criterion no check executes is put to the person who
                                          asked for the work, once; their yes is written into the
                                          card (`manual_verify_accepted_by`). The conversation
                                          checked it was theirs (`confirm._their_own_question`) —
                                          a requester is on no product allowlist — and the write
                                          only records it: the card may start, nothing is spent.

    file_cited_documents                  THE FIRST YES AUTHORISES IT (#1020). The attachments the
                                          confirmed draft cites are committed to the product's
                                          documents, internal by default, on the yes of whoever
                                          gave it: an admin, or the requester recording their own
                                          request, who is on no allowlist. The conversation gated
                                          that yes (`confirm._may_say_yes`); this only files what
                                          the confirmed text names, and nothing it does not.

Adding another is not forbidden. Leaving it off this list is.

WHERE IT RUNS. The agent works inside the DOCUMENTATION checkout, because that is what almost every
product question is about. It is given the path of the source checkout when one is available, but
whether it can read outside its working directory depends on the harness (`-s read-only` confines
Codex; Claude's tool allowlist does not). So code reading is stated as a bonus rather than promised
— an honest limitation is worth more than a capability that works on one engine and silently does
not on another.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NamedTuple

from beeverforge import namespace
from beeverforge.adapters.abilities import BOARD, TRACKER
from beeverforge.adapters.board.base import stage_column
from beeverforge.contracts.document import INTERNAL
from beeverforge.contracts.refs import (
    REF_AS_WRITTEN,
    board_key,
    canonical_ref,
    ref_label,
    ref_sort_key,
    split_repo_ref,
)
from beeverforge.observability import limits
from beeverforge.ops.impediment import PRODUCT_BOARD_UNREADABLE as _IMP_BOARD
from beeverforge.ops.impediment import PRODUCT_CANNOT_WRITE as _IMP_WRITE
from beeverforge.ops.impediment import PRODUCT_CORPUS_UNREADABLE as _IMP_CORPUS
from beeverforge.ops.impediment import PRODUCT_MOUNT_EMPTY as _IMP_MOUNT_EMPTY
from beeverforge.ops.impediment import PRODUCT_NO_CODE as _IMP_NO_CODE
from beeverforge.product import blockers_told, card_text, known
from beeverforge.product.authoring import (
    ALREADY_CLOSED,
    ALREADY_THERE,
    NOT_FOUND,
    NOT_REFUSED,
    NOT_VALID,
    NOT_WAITING,
    NOT_YOURS,
    WriteResult,
    both_digest,
    filed_by_the_product_role,
    issue_body,
    must_be_true,
    next_number,
    norm_criterion,
    proofs_follow_their_criteria,
    propose_requirement,
    replacement_refused,
    requirement_a_card_executes,
    requirement_file,
    supersede_requirement,
    text_digest,
    waiting_section,
    what_it_replaces,
    with_depends_on,
)
from beeverforge.product.corpus import requester_identity
from beeverforge.product.language import recorded
from beeverforge.product.loader import ProductContext, load_product_context
from beeverforge.product.queue import NAMED_CANDIDATES, PROPOSED_AT_ONCE, READ_WHOLE
from beeverforge.product.requester import forge_identity_for
from beeverforge.product.role import ProductAnswer, ProductRole

log = logging.getLogger("beeverforge.product")

#: The two mount names USED TO LIVE HERE, as `DOCS_DIRNAME`/`CODE_DIRNAME`, with a note saying the
#: prompt is told these paths and a rename that did not reach it would send the role looking in a
#: directory that does not exist. The note was right about the danger and wrong about the remedy:
#: two constants kept in step by hand are the danger, not the cure. `mounted()` now DERIVES the
#: names from where `compose()` actually put things, so there is nothing left to keep in step.

#: One lock per composed root — a project's cached view — so two turns never compose it at once,
#: and a turn's own view is never linked from a root another turn is rebuilding (#266 slice 2).
_VIEW_LOCKS: dict[str, threading.Lock] = {}
_VIEW_LOCKS_GUARD = threading.Lock()


def _view_lock(root: str) -> threading.Lock:
    with _VIEW_LOCKS_GUARD:
        return _VIEW_LOCKS.setdefault(root, threading.Lock())


def _visible(path) -> int:
    """How many entries an agent standing in `path` would actually see. -1 when the path is not
    there at all — a directory that exists and is empty and one that does not exist are different
    failures, and telling them apart is the whole point of counting."""
    from pathlib import Path as _P

    try:
        p = _P(str(path))
        if not p.is_dir():
            return -1
        return sum(1 for x in p.iterdir() if not x.name.startswith("."))
    except OSError:
        return -1


def _tell_the_factory(project, cause: str, detail: str, *, ok: bool) -> None:
    """One capability, one impediment — opened when it breaks, closed when it works.

    THE SEAM, and there is exactly one on purpose. Wiring this per symptom is how the mount would
    get a ticket and the unreadable corpus would not, which is the "lesson learned in one file and
    not copied" this codebase has paid for six times. Every place the platform promises something
    and cannot deliver comes through here.

    Closing on success is what makes the board converge instead of accumulating: nobody marks an
    impediment resolved, the next working mount does it, and the evidence goes in the comment
    (ADR-0021 — a loop closes by observation, never by self-report).
    """
    from beeverforge.ops import impediment

    try:
        if ok:
            impediment.resolved(project, cause, evidence=detail)
        else:
            impediment.report(project, cause, detail)
    except Exception:  # noqa: BLE001 — reporting trouble must never become trouble
        log.warning("could not report the factory impediment %s", cause, exc_info=True)


def _docs_root(module, *, default: str) -> Path | None:
    """Where the documentation is in `module`'s view: at its root, or under `docs/` beside the
    sources — as `_workspace` built it (`_docs_at`), or `default` for a view somebody else built.

    A FUNCTION OF THE MODULE'S STATE, NOT A METHOD, because `mounted` is asked of stand-ins that
    carry the state and none of the methods."""
    root = getattr(module, "_combined", None)
    if not root:
        return None
    at = getattr(module, "_docs_at", None) or default
    return Path(root) if at == "." else Path(root) / at


def _with_facts(out: dict[str, str], facts, root, *, knowledge: bool = False) -> dict[str, str]:
    """`mounted` plus the `facts` door — ONLY when its manifest is on disk (#33). The same rule
    the `okf` key follows one line up: the prompt is built in a process that does not stand in
    the workspace, so the existence question is answered here, where the absolute path is.

    AND THE KNOWLEDGE SOURCE'S DOOR (ADR-0052 D15) — `knowledge`, the file of what it found, only
    when this pass's pack holds that file or the line saying the source could not be searched: a
    prompt names the file only for a pack that has it (`_write_facts`, `_knowledge_said`)."""
    if facts and root and (Path(facts) / "README.md").is_file():
        out["facts"] = os.path.relpath(str(facts), str(root))
        if knowledge:
            from beeverforge.product.knowledge_found import FILE

            out["knowledge"] = os.path.relpath(str(Path(facts) / FILE), str(root))
    return out


def _the_read_model(module, root) -> dict:
    """What the facts pack is handed of the product's read model (#267): `{"model", "speaker"}`,
    or `{}` when this pass is not answering somebody's question.

    ONLY FOR AN ANSWER. `answer()` marks the module (`_facts_for`); a draft, a judgement or a
    survey writes the pack it always wrote. The model reads the floor, the jobs, the threads and
    the forge — worth it for "why did #42 stop?", not for "is this a yes?".

    ONCE PER MODULE, which is once per turn: the module is built fresh for every message, and the
    role is built more than once inside one.

    THE SPEAKER ONLY IN A VIEW OF THE TURN'S OWN. The files may call the person asking "you" only
    when no other conversation's turn can read them; a turn that fell back to the shared directory
    (`_own_view`'s degrade) gets files that name nobody at all."""
    if not hasattr(module, "_facts_for"):
        return {}
    if "_product_model" not in vars(module):
        try:
            from beeverforge.product import model as read_model

            ctx = module.context()
            # THE LOOPS ARE THE AGENDA THIS CONVERSATION MAY READ (#267 slice 3), in the model as
            # in `loops.md`: its now.md and the briefing are read by this turn, and a decision
            # asked in somebody's private conversation is not this room's to see, named or not
            conversation = str(getattr(module, "_conversation", "") or "")
            module._product_model = read_model.build(
                module.project, corpus=ctx.corpus if ctx.available else None,
                loops_seen=lambda member: _loops_seen_in(member, conversation, member.name),
                imported=_the_import(module))
        except Exception as exc:  # noqa: BLE001 — the pack it always wrote still goes out
            log.warning("[%s] the product's read model could not be built (%s) — the facts "
                        "pack goes without it", getattr(module.project, "name", "?"), exc,
                        exc_info=True)
            module._product_model = None
    model = module._product_model
    if model is None:
        return {}
    own = bool(root) and getattr(module, "_turn_view", None) == str(root)
    # AND THE DOCUMENTS THIS TURN IS SHOWN BY NAME: every one, whoever the turn answers and
    # whoever else may read the pack (the product owner's decision of 2026-09-25)
    audience = getattr(module, "_documents_audience", INTERNAL)
    return {"model": model, "speaker": module._facts_for if own else "", "audience": audience}


def _the_import(module) -> dict | None:
    """The newest import as this turn's model carries it (#994), or None — nothing was imported,
    or a stand-in that carries no checkout. A record that cannot be read costs this field only."""
    under = getattr(module, "import_under_review", None)
    if not callable(under):
        return None
    try:
        found = under()
    except Exception as exc:  # noqa: BLE001 — the model goes out without it, and the log says why
        log.warning("[%s] the newest import could not be read (%s)",
                    getattr(module.project, "name", "?"), exc, exc_info=True)
        return None
    return found.as_dict() if found is not None else None


def _the_sight(module):
    """The turn's sight (`ProductModule.sight`), or None for a stand-in that carries the module's
    state and none of its methods — the prompt then says nothing it did not check."""
    look = getattr(module, "sight", None)
    return look() if callable(look) else None


def _the_chain(module, read_model: dict) -> str:
    """The traceability chain for this turn's facts pack (#268 slice 3, `product/chain.py`) — only
    for an answer to somebody, like the read model it walks; "" otherwise, or when it could not be
    walked (said in the log, and the pack goes out without it).

    A FUNCTION OF THE MODULE'S STATE, like `_the_read_model`: it is asked of stand-ins too."""
    if not hasattr(module, "_facts_for"):
        return ""
    from beeverforge.product import chain
    from beeverforge.product.sources import declared

    try:
        docs = _docs_root(module, default="docs")
        made = chain.build(read_model.get("model"), _the_sight(module),
                           declared=declared(docs).repos if docs is not None else [],
                           docs_root=docs)
        mounted = getattr(module, "mounted", None)
        where = (mounted() if callable(mounted) else {}).get("docs") or "docs"
        return made.render(docs=where)
    except Exception as exc:  # noqa: BLE001 — the pack it always wrote still goes out
        log.warning("[%s] the chain could not be walked (%s) — the facts pack goes without it",
                    getattr(getattr(module, "project", None), "name", "?"), exc, exc_info=True)
        return ""


def _the_briefing(module):
    """The briefing this turn's answer carries (#267 slice 2, `product/briefing.py`), rendered for
    the person it answers and in their register — or None: the switch is off, the pass answers
    nobody, or there is no read model.

    ALWAYS "YOU" FOR THE SPEAKER, unlike the files. The files may be read by another
    conversation's turn when the view degrades to the shared directory (`_the_read_model`); the
    prompt is this turn's alone.

    ONCE PER MODULE, like the model it is rendered from — the role is built more than once in a
    turn — and ONE LOG LINE, which is what #266's battery (#281) reads to tell its two arms apart
    and to size the one that carries it."""
    if not hasattr(module, "_facts_for"):
        return None
    if "_briefing" in vars(module):
        return module._briefing
    from beeverforge.product import briefing as situation

    name = getattr(module.project, "name", "?")
    made = None
    model = vars(module).get("_product_model")
    if not situation.enabled():
        log.info("BEEVERFORGE_PRODUCT_BRIEFING project=%s state=off (%s) — the answer carries the "
                 "board section instead", name, situation.SWITCH_ENV)
    elif model is None:
        log.info("BEEVERFORGE_PRODUCT_BRIEFING project=%s state=no-model — the answer carries the "
                 "board section instead", name)
    else:
        try:
            made = situation.render(model, speaker=module._facts_for,
                                    raw=bool(getattr(module, "_raw_diagnosis", False)),
                                    audience=getattr(module, "_documents_audience", INTERNAL))
            log.info("BEEVERFORGE_PRODUCT_BRIEFING project=%s state=on lines=%d chars=%d "
                     "left_out=%d raw=%s", name, len(made.lines), len(made.text), made.left_out,
                     "yes" if made.raw else "no")
        except Exception as exc:  # noqa: BLE001 — the board section still goes out
            log.warning("[%s] the briefing could not be rendered (%s) — the answer carries the "
                        "board section instead", name, exc, exc_info=True)
    module._briefing = made
    return made


def _the_search_scope(module, root) -> tuple[str, str, bool]:
    """`(audience, conversation, own)` a turn's searches of the product's memory run with (#269
    slice 2): the documents the turn may be shown, the conversation it answers in, and whether
    the facts pack is this turn's alone. A pack another conversation's turn may read — the shared
    view's degrade — is searched as a room: the client's audience, and no private line at all."""
    own = bool(root) and getattr(module, "_turn_view", None) == str(root)
    audience = getattr(module, "_documents_audience", INTERNAL)
    return audience, str(getattr(module, "_conversation", "") or ""), own


def _the_attachments(module) -> tuple[dict[str, str], list[tuple[str, bytes]]]:
    """The files the turn is handed (#336, #381), for the pack: `({found name: text},
    [(found name, image bytes)])` — and, on the module, the line per file the role is told.
    Read once per conversation and set of files, which is once per turn; `({}, [])` for a
    conversation without files.

    THE CONVERSATION'S FILES, NOT THE MESSAGE'S (#381). The files the message being answered
    carries, and after them up to `MAX_PER_MESSAGE` sent earlier in the same conversation, newest
    first, each line marked `earlier`. A file belongs to the conversation it was sent in (#336) —
    the store binds it there, lists it there and serves it back there — and a turn handed only the
    current message's files read in its own history that a screenshot was sent, could not reach it,
    and told the person it never arrived. Both go through `for_the_turn`, so an earlier file is
    found again as sent in THIS conversation, exactly as the message's own are.

    A READ STANDS ONLY FOR WHAT IT READ (#876). The judge of a pending proposal (`confirmed`)
    builds the role before the engine hands the module the message's files (`answer`) or its
    conversation (`answering_in`). Kept "once per module", its empty read was the answer's: a file
    sent while a proposal waited reached the role as its name alone, and so did every earlier one
    while the proposal stayed. So the read is reused only for the same conversation and files."""
    files = list(getattr(module, "_attachments", ()) or ())
    conversation = str(getattr(module, "_conversation", "") or "")
    asked = (conversation, tuple(str(f.get("id", "")) for f in files if isinstance(f, dict)))
    if "_attached_read" in vars(module) and vars(module).get("_attached_for") == asked:
        return module._attached_read
    module._attached_for = asked
    module._attached_listed = []
    module._attached_read = ({}, [])
    earlier = _sent_earlier(module, conversation, files)
    if not files and not earlier:
        return module._attached_read
    from beeverforge.product.attachments import Attachment, for_the_turn

    texts, images, listed = {}, [], []
    if files:
        try:
            wanted = [Attachment(id=str(f.get("id", "")), name=str(f.get("name", "")),
                                 type=str(f.get("type", "")), size=int(f.get("size") or 0))
                      for f in files if isinstance(f, dict)]
            texts, images, listed = for_the_turn(module.project, wanted,
                                                 conversation=conversation)
        except Exception:  # noqa: BLE001 — the answer goes out, and the role is told the files failed
            log.warning("[%s] the message's files could not be read",
                        getattr(module.project, "name", "?"), exc_info=True)
            texts, images = {}, []
            listed = [{"n": n, "name": str(f.get("name", "a file")), "file": "",
                       "said": "could not be read just now"}
                      for n, f in enumerate(files, start=1) if isinstance(f, dict)]
    if earlier:
        # NUMBERED AFTER THE MESSAGE'S OWN, so the two never share a name in the pack; and read
        # apart from them, so an earlier file that breaks its reader costs only the earlier ones
        try:
            old_texts, old_images, old_listed = for_the_turn(
                module.project, earlier, conversation=conversation, earlier=True,
                first=len(files) + 1)
            texts, images, listed = ({**texts, **old_texts}, [*images, *old_images],
                                     [*listed, *old_listed])
        except Exception:  # noqa: BLE001 — the turn goes on with the message's own files
            log.warning("[%s] the conversation's earlier files could not be read",
                        getattr(module.project, "name", "?"), exc_info=True)
    module._attached_listed = listed
    module._attached_read = (texts, images)
    return module._attached_read


def _documents_sent_here(module) -> list:
    """The documents of the conversation, for a draft written from it (`role.draft`): the same
    readings the turn's answer was handed, the message's own first. An image is none of them: its
    text is in no file, and the answer the draft is written from looked at it. Nor is one sent
    earlier that nobody could read: the person was told when they sent it."""
    from beeverforge.product.from_chat import FiledDocument

    texts, _images = _the_attachments(module)
    return [FiledDocument(name=str(line.get("name") or "a file"), path="",
                          text=texts.get(str(line.get("file") or ""), ""),
                          unread="" if line.get("file") else str(line.get("said") or ""),
                          left_out=int(line.get("left_out") or 0))
            for line in getattr(module, "_attached_listed", None) or ()
            if (line["file"] in texts if line.get("file") else not line.get("earlier"))]


def _sent_earlier(module, conversation: str, files: list) -> list:
    """The files sent earlier in `conversation` that the message does not carry itself (#381) —
    `[]` when the store cannot be listed: a turn never fails because the earlier files could not
    be found, it goes on with the ones its message carries."""
    if not conversation:
        return []
    from beeverforge.product.attachments import sent_earlier
    from beeverforge.product.key import product_key

    try:
        return sent_earlier(product_key(module.project), conversation,
                            besides=[f.get("id", "") for f in files if isinstance(f, dict)])
    except Exception:  # noqa: BLE001 — the message's own files are handed all the same
        log.warning("[%s] the conversation's earlier files could not be listed",
                    getattr(module.project, "name", "?"), exc_info=True)
        return []


def _the_search_before_the_turn(module, root) -> tuple[dict[str, str], list[str]]:
    """THE ENGINE RETRIEVES BEFORE THE TURN (#269 slice 2, ADR-0053 D8): the product's index
    brought up to what this turn read — its corpus, its board, its conversations — then searched
    from the message, and the hits written as `found/before-the-turn.md` in the facts pack.
    `({}, [])` when this pass answers nobody or the switch is off; `({}, [gap])` when the memory
    could not be searched — a gap in the manifest, never "nothing was found".

    ONCE PER MODULE, which is once per turn: the role is built again for a draft or a judgement
    after the answer, and that pack carries the same file — the search is not run, nor recorded,
    a second time.

    NEVER UNDER THE SEMAPHORE, and nowhere near it: this runs while the pack is written, before the
    model is asked, and the search itself refuses to run under the lock (`index/search.py`)."""
    from beeverforge.product import semaphore
    from beeverforge.product.index import retrieval

    question = str(getattr(module, "_question", "") or "")
    if not hasattr(module, "_facts_for") or not question.strip() or not retrieval.enabled():
        return {}, []
    if "_found_before" in vars(module):
        return module._found_before
    project = module.project
    if semaphore.held_here(project):
        return {}, []
    audience, conversation, own = _the_search_scope(module, root)
    try:
        ctx = module.context()
        cards = module._board_cards()
        retrieval.refresh(project, corpus=ctx.corpus if ctx.available else None,
                          requirements_dir=getattr(ctx, "requirements_dir", "requirements"),
                          cards=cards, said=retrieval.said_of(project))
        _found, text = retrieval.before_the_turn(
            project, question=question, said=str(getattr(module, "_said_before", "") or ""),
            audience=audience, conversation=conversation, own=own,
            held_from=str(getattr(module, "_held_from", "") or ""))
    except Exception as exc:  # noqa: BLE001 — the answer goes out without it, and says so
        # THE WORDS OF WHAT FAILED GO TO THE LOG, never into the manifest the role reads and a
        # client may be answered from (`_could_not`'s rule, for this branch too)
        log.warning("[%s] the product's memory could not be searched before the turn (%s)",
                    getattr(project, "name", "?"), exc, exc_info=True)
        module._found_before = ({}, [
            "the product's memory could not be searched before this message (the reason is in "
            "the platform's log) — what it holds about this is unknown, not absent: say you could "
            "not look, never that nothing was found"])
        return module._found_before
    module._found_before = ({f"{retrieval.FOUND_DIR}/{retrieval.BEFORE}": text}, [])
    # THE HITS THEMSELVES, for a knowledge source's safety net (`_the_knowledge_found`): what this
    # search handed the role is never handed again by another source
    module._found_before_hits = list(getattr(_found, "hits", None) or [])
    return module._found_before


def _the_knowledge_search(module):
    """THE SEARCH OF A KNOWLEDGE SOURCE FOR THIS MESSAGE (ADR-0052 D15), started now and running
    beside the rest of the pack — or None, with nothing read, asked or started, when no source is
    switched on, this pass answers nobody, or the message has no words
    (`product/knowledge_found.py`).

    THE ENGINE'S OWN QUERY (`retrieval.query_of`): the message, and the lines before it when it is
    too short to carry its subject — the same words the product's own search runs, so the two are
    two sources of one search. WITHIN THE PRODUCT, as the registry or the context repository names
    it; LEAVING OUT what the role reads natively — the context repository and this project's board.

    ONCE PER MODULE, which is once per turn, as the search before the turn: the role is built again
    for a draft or a judgement after the answer, and that pack carries the same file — the source
    is not searched a second time."""
    from beeverforge.adapters.knowledge_source import registry

    question = str(getattr(module, "_question", "") or "")
    if (not hasattr(module, "_facts_for") or not registry.reads_for(module.project)
            or not question.strip()):
        return None
    if "_knowledge_asked" not in vars(module):
        from beeverforge.product import knowledge_found
        from beeverforge.product.index.retrieval import query_of

        module._knowledge_asked = knowledge_found.ask(
            query_of(question, str(getattr(module, "_said_before", "") or "")),
            project=module.project, product=_the_knowledge_product(module),
            excluding=_read_natively(module), person=_the_knowledge_person(module))
    return module._knowledge_asked


def _the_knowledge_person(module) -> str:
    """THE PERSON A TURN'S SEARCH NAMES TO THE SERVICE (#916): the speaker, as the deployment's
    identity knows them (`answer`'s `speaker`, the platform's id for the person — never a word of
    the message) — and only when the product's binding asks for it (`product.knowledge.
    names_person`, off unless said, because the subject leaves the deployment). A turn nobody
    identified — the worker's own sweep, a guest of a chat vendor — names none."""
    from beeverforge.adapters.knowledge_source import registry
    from beeverforge.product.speaker import is_guest, is_shell

    who = str(getattr(module, "_facts_for", "") or "").strip()
    # A SHELL USER IS A LOGIN ON THE HOST, NOT A SUBJECT: no identity provider knows it
    if (not who or is_guest(who) or is_shell(getattr(module, "_facts_via", ""))
            or not registry.names_person(module.project)):
        return ""
    return who


def _the_knowledge_found(module) -> tuple[dict[str, str], list[str]]:
    """What the knowledge source had found by its bound: `found/knowledge.md` in the facts pack, or
    one gap in its manifest — and `({}, [])` when no search was started (`_the_knowledge_search`).
    Waited for once per module; the packs after the first carry the same file.

    LESS WHAT THE ROLE READS NATIVELY (the safety net, `knowledge_found.Native`): asked AFTER the
    product's own search, so the hits it handed this turn are known — the source was told to leave
    the same places out, and a passage that slipped through is dropped here and counted."""
    if "_known_before" not in vars(module):
        asked = _the_knowledge_search(module)
        # THE NET IS READ ONLY WHEN THERE ARE PASSAGES TO WEIGH: a source off, paused or not
        # configured here costs the turn no read of the index
        module._known_before = (asked.found(lambda: _read_natively_this_turn(module))
                                if asked is not None else ({}, []))
    return module._known_before


def _read_natively_this_turn(module):
    """What the role reads natively this turn, for the safety net: the context repository, the
    board's cards, the paths and texts of what the product's own search handed, the paths its
    index holds and their texts — asked only for the tails of the addresses weighed — the
    standing of the product's requirements, and the product's own repositories.

    THE PATHS ARE THE INDEX'S, THE TEXTS ARE THE TURN'S. A path is looked up in the index by the
    tails of the passages' addresses, in one question, and a document's text is read only for a
    path one ends in — and a path alone never drops a passage (`knowledge_found.Native`). A near
    copy of another path is compared with the hits handed this turn: comparing every passage with
    every item the index holds would cost each turn a read of the whole product. The source's own
    leaving-out already removes the context repository and its copies; this net catches what
    slipped through where the role would read it twice."""
    from beeverforge.product.index.items import CARD
    from beeverforge.product.knowledge_found import Native, place_of

    repositories = {place.container for place in _read_natively(module) if place.kind == "git"}
    link = getattr(module.project, "product", None)
    repositories.add(str(getattr(link, "docs_repo", "") or ""))
    tracker = str(getattr(getattr(module.project, "tracker", None), "repo", "") or "")
    try:
        cards = module._board_cards() or []
    except Exception:  # noqa: BLE001 — the other checks still stand
        log.debug("the board could not be read for the knowledge source's safety net",
                  exc_info=True)
        cards = []
    hits = list(getattr(module, "_found_before_hits", None) or [])
    return Native(
        repositories=frozenset(place_of(each) for each in repositories if each),
        cards=frozenset(f"{place_of(tracker)}/issues/{str(card.number).lstrip('#')}"
                        for card in cards if tracker and getattr(card, "number", "")),
        paths=frozenset(str(hit.source).lower() for hit in hits if hit.kind != CARD),
        texts=tuple(str(hit.text) for hit in hits),
        requirements=_requirements_standing(module),
        text_at=functools.partial(_text_the_index_holds, module.project),
        index_paths=functools.partial(_paths_the_index_holds, module.project),
        own=frozenset(place_of(each) for each in _the_products_own(module) if each))


def _the_products_own(module) -> set[str]:
    """The product's own repositories, `owner/name`: this project's, and every source its context
    repository declares — {} when neither can be said."""
    own: set[str] = set()
    try:
        from beeverforge.adapters.forge.registry import repo_of

        own.add(str(repo_of(module.project) or ""))
    except Exception:  # noqa: BLE001 — a project shape with no repository names none
        log.debug("this project names no repository of its own", exc_info=True)
    try:
        docs = getattr(module.context(), "docs", None)
        own.update(str(each) for each in (getattr(docs, "sources", None) or []))
    except Exception:  # noqa: BLE001 — the project's own still stands
        log.debug("the product's sources could not be read", exc_info=True)
    return own


#: How many paths one question to the index names: SQLite's bound on a statement's parameters.
_PATHS_PER_QUESTION = 500


def _paths_the_index_holds(project, paths: frozenset[str]) -> frozenset[str]:
    """Which of `paths` the product's index holds a document, decision or requirement at — asked
    for those alone, never the whole index; empty when it has none yet, or cannot be read: never
    an index created by asking."""
    from beeverforge.product.index.items import DECISION, DOCUMENT, REQUIREMENT
    from beeverforge.product.index.store import Index
    from beeverforge.product.key import product_key

    asked = sorted(paths)
    held: set[str] = set()
    try:
        index = Index(product_key(project))
        if not asked or not index.path.is_file():
            return frozenset()
        with index.open() as con:
            for at in range(0, len(asked), _PATHS_PER_QUESTION):
                part = asked[at:at + _PATHS_PER_QUESTION]
                rows = con.execute(
                    f"SELECT DISTINCT lower(source) AS source FROM items WHERE kind IN (?, ?, ?) "
                    f"AND lower(source) IN ({', '.join('?' * len(part))})",
                    (DOCUMENT, DECISION, REQUIREMENT, *part)).fetchall()
                held.update(str(row["source"]) for row in rows)
    except Exception:  # noqa: BLE001 — the hits handed this turn still stand
        log.debug("the product's index could not be read for the knowledge source's safety net",
                  exc_info=True)
        return frozenset()
    return frozenset(held)


def _text_the_index_holds(project, path: str) -> str:
    """Every text the product's index holds of the document at `path`, one after the other — ""
    when it holds none, or cannot be read."""
    from beeverforge.product.index.items import DECISION, DOCUMENT, REQUIREMENT
    from beeverforge.product.index.store import Index
    from beeverforge.product.key import product_key

    try:
        index = Index(product_key(project))
        if not index.path.is_file():
            return ""
        with index.open() as con:
            rows = con.execute("SELECT text FROM items WHERE lower(source) = ? AND kind IN "
                               "(?, ?, ?)", (path, DOCUMENT, DECISION, REQUIREMENT)).fetchall()
    except Exception:  # noqa: BLE001 — a document whose text cannot be read is never dropped
        log.debug("the product's index could not be read for a document's text", exc_info=True)
        return ""
    return "\n".join(str(row["text"]) for row in rows)


def _requirements_standing(module) -> dict:
    """The product's requirements as the index reads their standing — number → `{"status",
    "successor"}` — from the corpus this turn read; {} when it has none."""
    from beeverforge.product.corpus import DROPPED as REQ_DROPPED
    from beeverforge.product.corpus import SUPERSEDED as REQ_SUPERSEDED
    from beeverforge.product.index.items import CURRENT, DROPPED, SUPERSEDED

    try:
        ctx = module.context()
        corpus = ctx.corpus if ctx.available else None
    except Exception:  # noqa: BLE001 — without the corpus no passage is called history
        log.debug("the corpus could not be read for the knowledge source's supersession",
                  exc_info=True)
        return {}
    standing = {}
    for requirement in getattr(corpus, "requirements", None) or []:
        status = (SUPERSEDED if requirement.status == REQ_SUPERSEDED
                  else DROPPED if requirement.status == REQ_DROPPED else CURRENT)
        standing[int(requirement.number)] = {
            "status": status,
            "successor": requirement.superseded_by if status == SUPERSEDED else None}
    return standing


def _the_knowledge_product(module) -> str:
    """The product the source is searched within: the registry's `product.knowledge.product`, else
    the `product:` the context repository's own manifest declares — the name BeeverForge Knowledge
    reads a product by — else "" and the role's scope alone decides."""
    from beeverforge.adapters.knowledge_source import registry

    named = registry.product_named_by(module.project)
    if named:
        return named
    try:
        docs = getattr(module.context(), "docs", None)
    except Exception:  # noqa: BLE001 — no name is survivable: the role's own scope still bounds it
        log.debug("the product's context could not be read for its name", exc_info=True)
        return ""
    return str(getattr(docs, "product", "") or "").strip()


def _read_natively(module) -> tuple:
    """The places whose documents the role reads natively, for the source to leave out: the
    product's context repository, by the address a person opens it at (its coordinate when the
    forge cannot say one), and this project's board, by the project's name."""
    from beeverforge.adapters.knowledge_source.base import Place
    from beeverforge.product.config import normalize_repo

    places = []
    address = ""
    try:
        address = module._docs_url() if hasattr(module, "_docs_url") else ""
    except Exception:  # noqa: BLE001 — the coordinate below still names it
        log.debug("the context repository's address could not be said", exc_info=True)
    link = getattr(module.project, "product", None)
    address = address or normalize_repo(str(getattr(link, "docs_repo", "") or ""))
    if address:
        places.append(Place(kind="git", container=address))
    name = str(getattr(module.project, "name", "") or "")
    if name:
        places.append(Place(kind="factory", container=name))
    return tuple(places)


def _takes(fn, name: str) -> bool:
    """Whether `fn` declares the keyword `name`, by name or through `**kwargs` — read from the
    signature, so a double written before the keyword is called exactly as before."""
    import inspect

    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind is inspect.Parameter.VAR_KEYWORD
                                 for p in params.values())


def _documents_named_by(module, requirement, docs_path) -> list:
    """The documents people gave that the requirement names (`from_chat.kept_for`), for a breakdown
    nobody handed any. `[]`, said in the log, when they could not be read: the cards are written
    all the same, and a card that rests on a document it does not quote is not filed."""
    from beeverforge.product import from_chat

    try:
        return from_chat.kept_for(module.project, requirement, str(docs_path or ""))
    except Exception:  # noqa: BLE001 — see above
        log.warning("BEEVERFORGE_PRODUCT_DOCUMENTS_UNREAD project=%s — the documents a requirement "
                    "names were not handed to its breakdown",
                    getattr(module.project, "name", "?"), exc_info=True)
        return []


def _time_left(budget: float, *, since: float) -> float:
    """Seconds a breakdown still has for one more card: its own budget's and, where a person's turn
    runs it, the turn's, less what one card may take (`cards.A_CARD_SECONDS`). A turn ended while
    its breakdown ran lost the question about the requirement it had just written."""
    from beeverforge.product import stop
    from beeverforge.product.cards import A_CARD_SECONDS

    left, turn = budget - (time.monotonic() - since), stop.left()
    return left if turn is None else min(left, turn - A_CARD_SECONDS)


def _not_reached(draft, lang, *, rounds_left: int, asked_for: bool) -> WriteResult:
    """A front this round of the breakdown had no time for, with who opens it: the next round, when
    one follows (`retry`, and `unreached` so that it is no round of its writer's); the breakdown
    the agreement starts, when a person's turn ran this one; else whoever asks again."""
    from beeverforge.product import stop
    from beeverforge.product.voice import breakdown_said

    title = draft.title.strip()
    act, why = "break a requirement into work", "breakdown budget spent"
    if rounds_left > 0:
        held = _held(breakdown_said("out_of_time_next", title=title, language=lang), act=act,
                     why=why)
        because = breakdown_said("because_out_of_time_next", language=lang)
    elif not asked_for and stop.left() is not None:
        held = _held(breakdown_said("out_of_time_agreed", title=title, language=lang), act=act,
                     why=why)
        because = breakdown_said("because_out_of_time_agreed", language=lang)
    else:
        held = _held(breakdown_said("out_of_time", title=title, language=lang), act=act, why=why)
        because = breakdown_said("because_out_of_time", language=lang)
    return replace(held, because=because, unreached=True, retry=rounds_left > 0)


def _with_what_was_left_out(drafts, results: list[WriteResult], lang) -> list[WriteResult]:
    """`results`, the first one carrying what the person is told of a document the breakdown was
    not written from whole (`WriteResult.left_out`)."""
    from beeverforge.product.voice import documents_left_out

    said = documents_left_out(getattr(drafts, "documents_left_out", None), language=lang)
    return [replace(results[0], left_out=said), *results[1:]] if said and results else results


def _breakdown_inputs(module, issues_for, carrying, sources: list, missing=(), *,
                      only: bool = False) -> dict:
    """The keywords the decomposition is handed beyond the requirement — each only when its
    `issues_for` takes it, so a role or double written before it is called as before: the cards
    that already execute the requirement (#563) and what each source repository decided and must
    pass (#486). `sources` is the list the breakdown already read, never read a second time."""
    out = {"carrying": carrying} if _takes(issues_for, "carrying") else {}
    if missing and _takes(issues_for, "missing"):
        out["missing"] = list(missing)
        # …THOSE ALONE, when a person confirmed which they are (`lacking.order`)
        if only and _takes(issues_for, "only_missing"):
            out["only_missing"] = True
    if _takes(issues_for, "rules"):
        out["rules"] = _sizing_rules(
            sources, getattr(module, "_mounted_sources", None) or {},
            getattr(module, "_missing_sources", None) or {},
            project=getattr(module, "project", None), own=_own_repo(module))
    return out


#: What a source reads as when the reader itself broke; why is in the operator's log (#486).
_SIZING_READER_BROKE = ("the platform's reader failed (the operator's log names why), so it was "
                        "not read")


def _own_repo(module) -> str:
    """The project's own source repository, or "" when it cannot be said — then no source is read
    with the registry's row, and each is read at the default manifest path."""
    try:
        return module._source_repo() or ""
    except Exception:  # a source repo that cannot be named costs the row, never the breakdown
        log.warning("BEEVERFORGE_PRODUCT_SIZING_NO_OWN_SOURCE project=%s — the project's own "
                    "source could not be named, so every source is read at the default manifest "
                    "path", getattr(getattr(module, "project", None), "name", "?"), exc_info=True)
        return ""


def _of(table: dict, repo: str):
    """`table[repo]` — the spelling `sources:` declares, then the same repo written another way
    (an Azure URL beside a bare name)."""
    from beeverforge.product.config import repo_match

    if repo in table:
        return table[repo]
    return next((v for k, v in table.items() if k and repo_match(k, repo)), None)


def _sizing_rules(sources: list, mounted: dict, missing: dict, *, project, own: str = "") -> list:
    """What each source repository decided and must pass, for the breakdown's prompt (#486): its
    ADRs, conventions and declared gates, read from the checkout `_workspace()` mounted for this
    turn (`mounted`, repo to path) or unread with why it was not mounted (`missing`, repo to
    reason). The project's own source (`own`) is read with the registry's row (`project`).

    NEVER A STOPPED BREAKDOWN, AND ONE SOURCE AT A TIME: a source not mounted reads as unread with
    why; a reader that fails anyway on one source gives that source an unread reason and logs the
    failure, every other source is still read, and the breakdown still drafts and files."""
    return [_one_source(repo, mounted, missing, project=project, own=own) for repo in sources]


def _one_source(repo: str, mounted: dict, missing: dict, *, project, own: str):
    from beeverforge.product import sizing

    try:
        from beeverforge.product.config import repo_match

        row = project if own and repo_match(repo, own) else None
        return sizing.read_rules(repo, _of(mounted, repo), _of(missing, repo) or "", project=row)
    except Exception:  # whatever broke, the breakdown sizes without this source
        log.warning("BEEVERFORGE_PRODUCT_SIZING_UNREAD project=%s source=%s — its ADRs, "
                    "conventions and gates could not be read, so the breakdown sizes without them",
                    getattr(project, "name", "?"), repo, exc_info=True)
        return sizing.unread(repo, _SIZING_READER_BROKE)


def _gates_known(rules) -> list[str] | None:
    """The project's blocking checks as `name: command`, from the rules the breakdown read for its
    prompt — or None when they were not read, which says nothing to the floor (readiness check (c)
    must never judge on what is not known: a false positive starves the queue)."""
    if not rules:
        return None
    named: list[str] = []
    for source in rules:
        if source.gates_unread or source.no_manifest:
            return None
        named += [f"{g.name}: {g.command}" for g in source.gates]
    return named


def _the_view_s_gap(module) -> list[str]:
    """The manifest's word on what this turn's view leaves out (#269 slice 3): a count, never a
    name — "could not be shown" never becomes "is not there" (ADR-0041)."""
    held = int(getattr(module, "_view_withheld", 0) or 0)
    if not held:
        return []
    if held < 0:
        return ["the documents of the context repository could not be judged for this "
                "conversation, so none are in your workspace — what they say is unknown, not "
                "absent"]
    return [f"{held} document(s) of the context repository are not in your workspace: they may "
            f"not be shown to this conversation. Never say they do not exist, and never guess "
            f"what they say"]


def _done_before(module, text: str) -> list:
    """THE WHOLE MEMORY, FOR "WAS THIS DONE BEFORE?" (#269 slice 3, ADR-0053 D7): what the
    product's index holds that may be the thing asked for — requirements whatever became of them,
    closed cards of any age, documents, distilled conversations — searched in THIS turn's scope
    (`_the_search_scope`: the audience it may be shown, its own conversation) and recorded.

    OUTSIDE THE SEMAPHORE, ALWAYS: this runs while the turn is answered or drafted, before anything
    is staged, and the search itself refuses to run under the lock (`index/search.py`). `[]` when
    retrieval is off, when the calling thread holds the semaphore, or when the index could not be
    searched — a lead lost, said in the log, never an answer lost."""
    from beeverforge.product import semaphore
    from beeverforge.product.index import retrieval

    project = getattr(module, "project", None)
    if not str(text or "").strip() or not retrieval.enabled():
        return []
    try:
        if semaphore.held_here(project):
            return []
        audience, conversation, own = _the_search_scope(module, getattr(module, "_combined", None))
        return list(retrieval.done_before(project, text, audience=audience,
                                          conversation=conversation, own=own).hits)
    except Exception as exc:  # noqa: BLE001 — the board, the corpus and the loops still answer
        log.warning("[%s] the product's memory could not be searched for what was already asked "
                    "(%s)", getattr(project, "name", "?"), exc)
        return []


def _may_search(module) -> bool:
    """Whether this pass may offer the role `[[BUSCA: …]]` (#269 slice 2): an answer to somebody,
    with its facts pack written — where the hits go — and retrieval on."""
    from beeverforge.product.index.retrieval import enabled

    return (hasattr(module, "_facts_for") and bool(getattr(module, "_facts_dir", None))
            and bool(str(getattr(module, "_question", "") or "").strip()) and enabled())


def _log_mount(project, root, *, docs, code, mounted=(), missing=None) -> None:
    """State, every time, what the role was actually handed.

    WRITTEN AFTER AN HOUR OF GUESSING. Nina reported "o que está montado para mim veio vazio" and
    there was no way to tell whether the checkout was missing, the symlinks were broken, the
    registry named no source repo, or she was simply mistaken — because the one thing that decides
    what her prompt CLAIMS she can open was never recorded anywhere. Three silent exits led here
    and none of them left a trace.

    Counted, not just named: a path that exists and holds nothing is the exact state being
    reported, and a log line that prints the path without the count cannot distinguish it from a
    healthy mount. An empty mount is an ERROR — the prompt is about to promise files that are not
    there, which is the one thing this whole layer exists to prevent.

    EVERY SOURCE OF THE PRODUCT, AND ONE VERDICT (#268). `mounted` names the repositories placed and
    `missing` the ones that could not be, with the sentence the prompt carries. The prompt tells
    the role the team already knows when code is missing, so the impediment is opened for ANY
    declared source missing — not only the project's own — and closed only when none is. One
    verdict per turn: two calls with two verdicts would open and close the ticket in one message.
    """
    name = getattr(project, "name", project)
    n_root, n_docs = _visible(root), _visible(docs)
    n_code = _visible(code) if code else 0
    line = (f"project={name} root={root} entries={n_root} docs={docs} docs_entries={n_docs} "
            f"code={code or '(none)'} code_entries={n_code}")
    empty = n_root <= 0 or n_docs <= 0
    if empty:
        log.error("BEEVERFORGE_PRODUCT_MOUNT_EMPTY %s — the role is about to be told it can open "
                  "files "
                  "that are not there", line)
    else:
        log.info("BEEVERFORGE_PRODUCT_MOUNT %s", line)
    missing = dict(missing or {})
    said = "; ".join(f"{repo}: {why}" for repo, why in missing.items())
    (log.warning if missing else log.info)(
        "BEEVERFORGE_PRODUCT_SOURCES project=%s mounted=%s missing=%s", name,
        ",".join(mounted) or "(none)", said or "(none)")
    # the factory hears about it too, and keeps hearing until it works again
    if not isinstance(project, str):
        _tell_the_factory(project, _IMP_MOUNT_EMPTY, line, ok=not empty)
        _tell_the_factory(project, _IMP_NO_CODE,
                          f"{line}{f' missing={said}' if said else ''} — the agent answered "
                          f"without being able to open the code",
                          ok=bool(code) and n_code > 0 and not missing)


def _decision_key(label: str) -> str:
    """A stable, short identity for a decision, so re-asking it is recognised as the same one.

    Words rather than a hash: the key shows up in the ledger and in the panel, and `fechar-11-cards`
    is something a human can recognise while `a3f9c1` is a row nobody can act on."""
    import re as _re
    import unicodedata

    flat = unicodedata.normalize("NFKD", label.lower())
    flat = "".join(c for c in flat if not unicodedata.combining(c))
    words = [w for w in _re.findall(r"[a-z0-9#]+", flat) if len(w) > 2][:6]
    return "-".join(words)[:60] or "decisao"


def _asked_of(person: str, conversation: str) -> dict[str, str]:
    """Whom a decision is asked of, and where, as a loop's `context` holds it — `{}` for nobody.

    SEALED, NEVER NAMED (`speaker.sealed`). The ledger is read into every conversation's prompt —
    the decisions register the role opens, the "possibly already asked" section — and the chase
    reads `context["person"]` to address a reminder in the product's room. What scoping needs is
    to COMPARE a speaker with the person asked, so a digest is all that is kept: nobody's name
    reaches another conversation from here, and no reminder starts naming people it did not."""
    from beeverforge.product.conversation import is_private, owner_of, session_of
    from beeverforge.product.sessions import FIRST
    from beeverforge.product.speaker import sealed

    who = sealed(person)
    if not who:
        return {}
    # A PRIVATE ONE BY ITS OWNER (#335): asked in one of a person's sessions, it is on their agenda
    # in every one of them
    scope = {"asked_of": who, "asked_in": sealed(owner_of(conversation))}
    # …AND ANSWERED WHERE IT WAS ASKED (#718): which of them, as its session id — `FIRST` for the
    # person's first conversation. Read as "any of them", a message about something else in one
    # session closed, as answered, two decisions asked in another that nobody had answered: they
    # left the Pending tab and the chase stopped (measured on a deployment, 2026-11-26). The id
    # names nobody — the key it belongs to is the owner's, sealed above, and the server refuses a
    # session of anybody else's key (`conversation.session_key`) — and it is what the Pending tab
    # opens (#717, `agenda.Item.session`).
    if is_private(conversation):
        scope["asked_session"] = session_of(conversation) or FIRST
    return scope


def _scope_of(loop) -> dict[str, str]:
    ctx = loop.context or {}
    who = str(ctx.get("asked_of") or "")
    if not who:
        return {}
    scope = {"asked_of": who, "asked_in": str(ctx.get("asked_in") or "")}
    session = str(ctx.get("asked_session") or "")
    if session:
        scope["asked_session"] = session
    return scope


def _answered_by(loop, *, person: str, where: tuple[str, ...], room: str) -> bool:
    """Whether `person`, speaking in `where` (the conversation, and the room it lives in), is who
    this decision was asked of, there. A loop that records nobody — opened before #266 slice 4 —
    is answered by a message in its own room, which is the narrowest the old rows allow.

    THERE IS ONE CONVERSATION (#718): a loop that records which of its owner's conversations it
    was asked in is answered in that one alone. One recorded before that, which cannot say, keeps
    the owner's reading — any of their conversations — because leaving it open for ever would be
    the other silent failure."""
    from beeverforge.product.conversation import owner_of, session_of
    from beeverforge.product.sessions import FIRST
    from beeverforge.product.speaker import sealed

    scope = _scope_of(loop)
    if not scope:
        return loop.about == room
    if scope["asked_of"] != sealed(person):
        return False
    session = scope.get("asked_session")
    if session:
        # a room in `where` is nobody's owner key, so it never matches `asked_in`
        return any(sealed(owner_of(w)) == scope["asked_in"]
                   and (session_of(w) or FIRST) == session for w in where if w)
    return scope["asked_in"] in {sealed(owner_of(w)) for w in where if w}


def _acceptances_here(project, ledger, conversation: str | None) -> list:
    """The open acceptances a message in `conversation` may answer (#267 slice 3).

    AN ACCEPTANCE ASKED IN A PRIVATE CONVERSATION IS ANSWERED THERE, AND NOWHERE ELSE: the delivery
    was announced to the person who asked, where they asked (`lifecycle.loops.announce`), and
    somebody else's "funcionou" in the room must neither close it nor be told which delivery it
    closed. One asked in the room is answered from anywhere, as every acceptance was before.
    `None` — a caller that names no conversation — reads them all, as before; "" is a conversation
    nobody could name, which answers the room's alone. The one rule the agenda and the chat use
    (`agenda.sees`)."""
    from beeverforge.memory.ledger import ACCEPTANCE, waiting
    from beeverforge.product.followup import OWNER

    open_acc = [x for x in waiting(ledger, owner=OWNER) if x.kind == ACCEPTANCE]
    if conversation is None:
        return open_acc
    from beeverforge.product import agenda, events

    here = agenda.Viewer(own=conversation)
    room = events.room_of(project)
    return [x for x in open_acc if agenda.sees(here, agenda.audience(x, room=room))]


def _loops_seen_in(project, conversation: str, name: str) -> list:
    """THE ROLE'S AGENDA, AS THE CONVERSATION IT IS ANSWERING MAY READ IT (#267 slice 3) — the
    ledger the facts pack renders (`loops.md`, `decisions.md`), filtered by the one rule the
    panel's agenda and the chat use (`agenda.visible`): the room's items, and `conversation`'s own.
    A room's turn is read by everyone in the room, so it never carries a delivery owed to somebody
    in their private conversation; a turn nobody's conversation is known for (the factory's own)
    reads the room's alone."""
    from beeverforge.memory import store as loop_store
    from beeverforge.product import agenda, events

    return agenda.visible(loop_store.read(name), agenda.Viewer(own=conversation),
                          room=events.room_of(project))


def _parked_for_the_role(project, *, diagnosed: bool) -> dict | None:
    """`{ref: parked.Parked}` for every parked card of `project` (#482) — `None` when that could
    not be read, which the role's prompt says rather than reading the board's column as the
    truth. Each carries the park's `asks`, so the role tells how a park that asks a decision is
    answered (with one of its options), as `parked_view` does. The tech-lead's recommendation is
    read only when `diagnosed` — an engineer, in a private conversation (ADR-0052 D10); every
    other turn's map carries `""` for it."""
    from beeverforge.product import parked

    found = parked.read(project, diagnosed=diagnosed)
    return None if found is None else dict(found)


def _the_yeses_here(module):
    """The read of every line of the conversation this turn answers in, for what each yes of it
    wrote (`facts.render_written`) — None outside a conversation. THE WHOLE CONVERSATION, not its
    tail: the cards an evening's confirmation covered were past the tail the next morning, and the
    role could not say which they were."""
    conversation = str(getattr(module, "_conversation", "") or "")
    if not conversation:
        return None
    from beeverforge.memory import transcript

    return functools.partial(transcript.rows_of, module.project, conversation)


def _hand_the_role_its_parked(role, module, *, register: str) -> None:
    """The role's parked cards (#482), SAID IN THE TURN'S REGISTER (ADR-0052 D10): the tech-lead's
    recommendation is read for an engineer in private alone; a turn nobody's register is known for
    is a client's.

    READ ONCE PER MODULE, which is once per turn (`_the_read_model`'s rule): the role is built more
    than once inside one, and each build read the engine's list and every parked card's thread
    again — the tracker's quota (#478). Kept by whether the diagnosis was read, so a turn's two
    registers never share a map."""
    from beeverforge.product.speaker import CLIENT, ENGINEER

    role.parked_register = register or CLIENT
    diagnosed = role.parked_register == ENGINEER
    # declared on `ProductModule`; a stand-in module the role is built for (the tests' namespaces)
    # gets its own here
    read = vars(module).setdefault("_parked_read", {})
    if diagnosed not in read:
        read[diagnosed] = _parked_for_the_role(module.project, diagnosed=diagnosed)
    role.parked = read[diagnosed]


def _hand_the_role_its_states(role, module) -> None:
    """What each card the factory has taken IS NOW, for the prompt's own board: the sentences the
    files say (`model._states_of`), from the model they were written from. `{}` for a pass that
    answers nobody, whose board is the columns alone, as before."""
    model = vars(module).get("_product_model")
    name = str(getattr(module.project, "name", "") or "")
    now = (getattr(model, "now", None) or {}).get(name) or {}
    role.states = {ref: str(found.get("said") or "")
                   for ref, found in (now.get("states") or {}).items()}


def may_act(project, user_id: str, *, via: str = "api") -> bool:
    """Whether this PERSON may make the product role WRITE (a requirement PR, an issue).

    Empty allowlist = nobody. Reading is not gated: what the product promises is not a secret from
    the channel it is discussed in.

    BY PERSON, NEVER BY A VENDOR'S USER ID (#266 slice 6, ADR-0051 D16). `user_id` is a person of
    the platform — the id the identity provider knows them by, which is what `product.admins`
    lists. A chat add-on maps its own users to those people before a message reaches the door
    (`adapters/channel/base.py::PeopleOfAChannel`); a user it could not map is a GUEST
    (`speaker.GUEST`), and a guest is refused here whatever the list says — so no spelling an
    add-on invents for somebody it does not know can ever match an admin by accident. That rule
    only ever narrows: a person who could write before still can, by the same id.

    THE RULE ITSELF LIVES IN `policy.authz` NOW (C-26) — this is its PRODUCT scope, deliberately
    separate from the factory floor's, because the client who may approve a requirement and the
    operator who may skip a job are different trusts and always were. What moved is the answering,
    not the difference.

    `via` IS PROVENANCE, NOT PERMISSION — `authz.may` compares the id against the allowlist and
    never reads the channel. It is a parameter because it was once hardcoded to one vendor's name,
    and once the role gained a second transport (#98) that constant became a false statement
    inside the one record that says who authorised a change to a client's requirements. `api` when
    a caller does not say: the core's own name for a caller of its interface."""
    from beeverforge.identity.base import Subject
    from beeverforge.policy import authz
    from beeverforge.product.speaker import is_guest

    if not user_id or is_guest(user_id):
        return False
    return authz.is_admin(Subject(id=user_id, via=via), project, scope=authz.PRODUCT)


def unauthorized_message(project) -> str:
    """Said out loud, never silently ignored — a request that vanishes is indistinguishable from a
    broken bot, and the person tries again.

    In the CLIENT's terms (voice.py): naming a configuration file would be both useless and
    slightly insulting to someone who was never meant to edit one."""
    from beeverforge.product.voice import cannot_write

    return cannot_write(approvers=approvers_of(project),
                        language=getattr(project, "language", None))


def approver_logins(project) -> list[str]:
    """The ids whose yes approves, as the project lists them (`product.admins`): for deciding who
    is who, never for a sentence."""
    cfg = getattr(project, "product", None)
    return [str(a) for a in (getattr(cfg, "admins", None) or []) if str(a).strip()]


def approvers_of(project) -> list[str]:
    """The people whose yes approves, AS PEOPLE: the names a sentence that sends a person to them
    carries (#666) — each login by its person's display name, two logins of one person as one
    name (`identity.people.as_people`)."""
    from beeverforge.identity.people import as_people

    return as_people(approver_logins(project))


#: A ticket ref as a person types it back: `412`, `#412`, or a Jira-style `CONT-412`. Bounded so
#: ordinary conversation ("às 15h", a year, a phone number) cannot be swallowed whole — a stray
#: match only matters if it coincides with an OPEN release ref, which is the actual filter.
_REF_IN_TEXT = re.compile(r"#?\b([A-Za-z][A-Za-z0-9]{0,9}-\d{1,6}|\d{1,6})\b")


def _named_release(text: str, loops: list) -> object | None:
    """The one open loop among `loops` whose release ref is named in `text`, or None.

    THE FIX FOR #24 ITEM 2 (2026-08-04): the ambiguous-release reply used to say "diga o número"
    while no code anywhere read one back — the loop was already closed as a guess before the
    client could even answer. This is what makes that instruction true.

    ONLY RELEASE LOOPS ARE CANDIDATES. A delivery-acceptance loop's subject is a requirement, not
    a ticket somebody would type back — matching against it would resolve the wrong kind of
    ambiguity by coincidence.

    TWO DIFFERENT RELEASE REFS NAMED RESOLVES NOTHING, same as none: "o 412 e o 430 funcionaram"
    is still a guess about which ONE this reply settles, and a guess is exactly what this function
    exists to refuse. Case-insensitive on purpose — Jira mints `CONT-412` and people type
    `cont-412`, and those must not read as two tickets.
    """
    from beeverforge.product.followup import is_release

    mentioned = {canonical_ref(m).upper() for m in _REF_IN_TEXT.findall(text or "")}
    if not mentioned:
        return None
    candidates = [x for x in loops
                  if is_release(x) and canonical_ref(is_release(x)).upper() in mentioned]
    # ONE RELEASE, NOT ONE LOOP (#448 slice 4): asked in the room and of its requester, "funcionou
    # o #12" names one release that has two loops — that is a name, not a second guess
    return candidates[0] if len({_question_of(x) for x in candidates}) == 1 else None


def reopen_acceptance(project, subject: str, *, by: str, why: str = "", conversation: str = "",
                      ask: bool = True, language: str | None = "en",
                      speaker: str | None = None, look: bool = False):
    """REOPEN THE ACCEPTANCE OF `subject` THAT WAS SETTLED BY MISTAKE (K2 of the call of
    2026-12-11) — a "yes" to another question read as "it worked". IDEMPOTENT: an acceptance still
    open is left as it is and said so; one never asked is said so. A new acceptance loop is opened
    with the closed one's context (where it was asked, of whom), its record naming the close it
    undoes (`reopened_from`, `reopened_outcome`); the ledger is append-only, so the mistaken close
    stays in the history.

    `conversation` narrows it to an acceptance asked there — what a person may reopen from the
    conversation they answered in. `ask` asks it again where it was asked, through the door, the
    line marked as asking it (`product/last_asked.py`); the role's act asks it in its own reply
    instead. A RELEASE's verdict went through the card's door — a release to production is not
    undone by reopening a question — and is refused, said (`_a_release_question`, read apart from
    the write, as `_close_a_delivery_s_acceptance` is).

    WHO MAY. `speaker` is the person asking through a conversation (the role's act): the person
    that question was asked of, or a product admin (`may_act`) — anybody else in the room cannot
    have the role undo another person's answer. A caller that names none is a door that checked
    already (the operator's row, `_a_product_admin`).

    `look` writes nothing: it answers what reopening it would come to, for a person to read first.

    SAYS ONLY WHAT HAPPENED: a ledger that cannot be read is "unread" (never "nothing to
    reopen"), a row the store did not take is "unwritten" (never "reopened", and nothing is asked
    again), and a question that could not be asked again is said so. NEVER RAISES."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, fold
    from beeverforge.product import followup as fu

    name = getattr(project, "name", "") or ""
    subject = fu.acceptance_subject(subject)

    def _said(state: str, **more: str):
        return fu.Reopened(state, subject, fu.reopen_said(state, subject, language=language,
                                                          **more))

    try:
        rows = loop_store.read(name, strict=True)
    except Exception as exc:  # noqa: BLE001 — said, and nothing changed
        log.warning("BEEVERFORGE_ACCEPTANCE_NOT_REOPENED project=%s subject=%s — the ledger could "
                    "not be read (%s)", name, subject, str(exc)[:160])
        return _said(fu.UNREAD)
    here = str(conversation or "")
    mine = [x for x in fold(rows) if x.kind == ACCEPTANCE and str(x.subject) == subject
            and (not here or here in (str((x.context or {}).get("conversation") or ""),
                                      str(x.about or "")))]
    if speaker is not None:
        yours = [x for x in mine if _asked_of_or_admin(project, x, speaker)]
        if mine and not yours:
            return _said(fu.NOT_YOURS)
        mine = yours
    if any(x.waiting for x in mine):
        return _said(fu.STILL_OPEN)
    closed = sorted((x for x in mine if x.state == "closed"), key=lambda x: str(x.ts))
    if not closed:
        return _said(fu.NOTHING_TO_REOPEN)
    last = closed[-1]
    if _a_release_question(last):
        return _said(fu.A_RELEASE)
    if look:
        return fu.Reopened(fu.REOPENED, subject, "", loop=last, was=str(last.outcome or ""),
                           asked=False)
    fresh = _open_again(name, last, by=by, why=why)
    if fresh is None:
        return _said(fu.NOT_WRITTEN)
    log.warning("BEEVERFORGE_ACCEPTANCE_REOPENED project=%s subject=%s was=%s asked_at=%s — "
                "settled by mistake, open again", name, subject, last.outcome, last.ts)
    asked = _ask_again(project, fresh) if ask else True
    was = fu.outcome_said(str(last.outcome or ""), language=language)
    reopened = _said(fu.REOPENED if asked else "reopened_unasked", was=was)
    return fu.Reopened(fu.REOPENED, subject, reopened.said, loop=fresh,
                       was=str(last.outcome or ""), asked=asked)


def _asked_of_or_admin(project, loop, speaker: str) -> bool:
    """Whether `speaker` may undo the answer to the acceptance `loop`: a product admin, or the
    person it was asked of (the person its announcement names), never a guest, never nobody."""
    from beeverforge.product.speaker import is_guest

    who = str(speaker or "").strip()
    if not who:
        return False
    if may_act(project, who):
        return True
    return (not is_guest(who)
            and str((loop.context or {}).get("asked_by") or "").strip() == who)


def _a_release_question(loop) -> bool:
    """Whether `loop` asked about a release — whose verdict is the card's door's, never reopened."""
    from beeverforge.product.followup import is_release

    return bool(is_release(loop))


def _open_again(project_name: str, closed, *, by: str, why: str):
    """A new acceptance loop with what `closed` carried, naming the close it undoes — or None, said
    in the log, when the ledger could not be written. Reads no release: its caller refused one."""
    from datetime import UTC, datetime

    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, open_loop
    from beeverforge.product.followup import OWNER
    from beeverforge.product.speaker import sealed

    fresh = open_loop(ACCEPTANCE, str(closed.subject), owner=OWNER,
                      ts=datetime.now(UTC).isoformat(), about=closed.about, context={
                          **{k: str(v) for k, v in (closed.context or {}).items()},
                          "reopened_from": str(closed.ts),
                          "reopened_outcome": str(closed.outcome or ""),
                          "reopened_by": sealed(by) if by else "",
                          "reopened_why": " ".join(str(why).split())[:300]})
    try:
        landed = loop_store.write(project_name, [fresh])
    except Exception as exc:  # noqa: BLE001 — said, and nothing changed
        log.warning("BEEVERFORGE_ACCEPTANCE_NOT_REOPENED project=%s subject=%s — the ledger could "
                    "not be written (%s)", project_name, closed.subject, str(exc)[:160])
        return None
    if landed != 1:
        # THE STORE NEVER RAISES (`store.write` logs and answers how many landed): a row it did
        # not take is a reopening that did not happen
        log.warning("BEEVERFORGE_ACCEPTANCE_NOT_REOPENED project=%s subject=%s — the ledger took "
                    "%s of 1 row", project_name, closed.subject, landed)
        return None
    return fresh


def _ask_again(project, loop) -> bool:
    """"DID IT WORK?" ASKED AGAIN where the acceptance `loop` was asked, through the door, the line
    marked as asking it, so a bare yes right after it answers it (`product/last_asked.py`)."""
    from beeverforge.product import events, followup, last_asked

    where = (str((loop.context or {}).get("conversation") or "") or str(loop.about or "")
             or events.room_of(project))
    text = followup.acceptance_question(loop, agent_name=events._agent(project),
                                        language=events.language_of(project, where))
    return events._tell(project, id=events._event_id("reopened", project, *loop.key),
                        conversation=where, text=text,
                        asks=last_asked.mark(last_asked.ACCEPTANCE, loop.subject))


def _named_requirement(text: str, loops: list) -> object | None:
    """The one open DELIVERY acceptance among `loops` whose requirement `text` names by number
    ("requisito 8", "REQ-0008") — the newest copy of it — or None: none named, or two (K2)."""
    from beeverforge.product.followup import is_release, requirements_named

    named = requirements_named(text)
    hits = [x for x in loops if not is_release(x) and str(x.subject) in named]
    if len({str(x.subject) for x in hits}) != 1:
        return None
    return max(hits, key=lambda x: x.ts)


def _named_by_its_card(text: str, loops: list) -> object | None:
    """The one open delivery among `loops` that delivered a card `text` names ("o #15 funcionou") —
    the newest copy of it — or None: none named, or cards of two."""
    from beeverforge.product.followup import cards_delivered, cards_named

    named = cards_named(text)
    hits = [x for x in loops if named & cards_delivered(x)]
    if len({_question_of(x) for x in hits}) != 1:
        return None
    return max(hits, key=lambda x: x.ts)


def _close_a_delivery_s_acceptance(project_name: str, ledger, loop, verdict: str) -> None:
    """Close the acceptance of a DELIVERY — "did it work?" about what was announced — with the
    person's verdict (`ProductModule.settle_acceptance`). Never a release's: its caller hands every
    release question back open, and the verdict on one counts only through the card's door, once
    the release gate knows who gave it (`engine._maybe_release`, #273, #448 slice 6). A function of
    its own so that the door's guard reads every release question's writer as the door's
    (`tests/test_the_card_lifecycle_has_one_door.py`)."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, close_by_observation

    rows = close_by_observation(ledger, {(ACCEPTANCE, loop.subject, loop.about): verdict})
    if rows:
        loop_store.write(project_name, rows)


def _question_of(loop) -> object:
    """What `loop` asks, for telling questions apart: a RELEASE is one question wherever it was
    asked — the room's copy and the requester's (#448 slice 4) — and any other loop is its own.
    Ambiguity is between questions; two copies of one are not a choice anybody can be asked to
    make."""
    from beeverforge.product.followup import is_release

    issue = is_release(loop)
    return ("release", canonical_ref(issue).upper()) if issue else loop.key


#: How the fact that nobody passed a board is told apart from a caller saying "do not place this".
#: `None` cannot express both, and conflating them is what left every filed card column-less.
_UNSET = object()


#: WHAT THE PEN SAYS WHEN IT FILES A CARD A PERSON ASKED FOR OR REPORTED, per language (#429) —
#: the replies of `file_ticket` and `file_defect`, which reach the person under the frame the
#: conversation's language chose.
_FILING = {
    "pt-BR": {
        "no_title": "preciso de um título para abrir o cartão.",
        "title_too_long_ticket": ("o título passa de {limit} caracteres — escreva um mais curto; "
                                  "nada foi aberto."),
        "title_too_long_defect": "o título passa de {limit} caracteres — nada foi registrado.",
        "ticket_exists": "já existe um cartão com esse título",
        "defect_exists": "já registrei esse problema antes",
        "ticket_failed": ("não consegui abrir o cartão agora. Nada foi escrito — o time foi "
                          "avisado e resolve."),
        "defect_failed": ("não consegui registrar esse problema agora. Nada foi escrito — o time "
                          "foi avisado e resolve."),
        "ticket_unplaced": ("abri o cartão, mas ainda não consegui posicioná-lo no quadro — "
                            "tento de novo de hora em hora."),
        "defect_unplaced": ("registrei o problema, mas ainda não consegui posicionar o cartão no "
                            "quadro — tento de novo de hora em hora."),
        "ticket_unplaced_by_hand": (
            "abri o cartão, mas não consegui posicioná-lo no quadro — ele fica fora do quadro até "
            "alguém o colocar lá."),
        "defect_unplaced_by_hand": (
            "registrei o problema, mas não consegui posicionar o cartão no quadro — ele fica fora "
            "do quadro até alguém o colocar lá."),
        "queue_retried": ("não consegui colocar o {number} na fila agora — ficou anotado, e eu "
                          "tento de novo dentro de uma hora."),
        "queue_refused": ("não consegui colocar o {number} na fila agora. O time foi avisado e "
                          "resolve."),
    },
    "en": {
        "no_title": "I need a title to open the card.",
        "title_too_long_ticket": ("the title is longer than {limit} characters — write a shorter "
                                  "one; nothing was opened."),
        "title_too_long_defect": ("the title is longer than {limit} characters — nothing was "
                                  "registered."),
        "ticket_exists": "a card with that title already exists",
        "defect_exists": "I registered that problem before",
        "ticket_failed": ("I could not open the card just now. Nothing was written — the team has "
                          "been told and will sort it out."),
        "defect_failed": ("I could not register that problem just now. Nothing was written — the "
                          "team has been told and will sort it out."),
        "ticket_unplaced": ("I opened the card, but could not place it on the board yet — I try "
                            "again every hour."),
        "defect_unplaced": ("I registered the problem, but could not place the card on the board "
                            "yet — I try again every hour."),
        "ticket_unplaced_by_hand": (
            "I opened the card, but could not place it on the board — it stays off the board until "
            "somebody places it there."),
        "defect_unplaced_by_hand": (
            "I registered the problem, but could not place the card on the board — it stays off "
            "the board until somebody places it there."),
        "queue_retried": ("I could not put {number} in the queue just now — it is noted, and I "
                          "try again within the hour."),
        "queue_refused": ("I could not put {number} in the queue just now. The team has been "
                          "told and will sort it out."),
    },
}


def unplaced_sentences(project, kind: str) -> dict[str, str]:
    """What a filing of `kind` (`ticket` or `defect`) says when its card reached no column, by which
    of the two it was: the hourly round places it, or a person has to."""
    from beeverforge.product.voice import _pick

    said = _pick(_FILING, getattr(project, "language", None))
    return {how: said[f"{kind}_{how}"] for how in ("unplaced", "unplaced_by_hand")}


def _filing_order(fronts, filed=()) -> list[int]:
    """The fronts' indexes with every front after the ones it builds on (#576), and otherwise in
    the decomposition's own order. Fronts that build on one another in a circle come before what
    stands on them, in their own order: none of them is filed (`_Waits.circle`), and what stands on
    one has to know that when its turn comes. `filed` are the ones already dealt with: only the rest
    is answered, in order after them."""
    from beeverforge.runtime import circles

    order: list[int] = list(filed)
    left = [i for i in range(len(fronts)) if i not in order]
    graph = {i: [b - 1 for b in getattr(fronts[i], "builds_on", None) or []] for i in left}
    while left:
        pick = next((i for i in left if all(b in order for b in graph[i])), None)
        if pick is None:
            pick = next(i for i in left if circles.through(graph, i))
        order.append(pick)
        left.remove(pick)
        graph.pop(pick)
    return order[len(filed):]


class _Waits:
    """WHAT THE FRONTS OF A BREAKDOWN AND THE CARDS OF THE BOARD WAIT FOR, TOGETHER, so a circle is
    seen before a card of it is filed (`circle`) — one among the fronts, one through cards already
    on the board or of another requirement, and one that would close when a card waiting on a
    missing part is given its number (`unfiled_waits`).

    `tickets` is the board as it was read (None: not read, and only the fronts are known). A front
    is its index here; a card of the board its `circles.key`."""

    #: how many times a breakdown's writer is asked to mend its circles, over the whole breakdown
    ASKED = 2

    def __init__(self, tickets, titled, *, default_repo: str = "") -> None:
        from beeverforge.contracts.waiting import as_titled
        from beeverforge.product.unfiled_waits import parts_awaited
        from beeverforge.runtime import circles

        self.repo, self.titled = default_repo, titled
        self.board = circles.of_the_board(tickets or (), default_repo=default_repo)
        self.awaited = {as_titled(p.title): [circles.key(w, default_repo) for w in p.waiting]
                        for p in parts_awaited(tickets or ())}
        self.labels = {circles.key(t.number, default_repo): ref_label(t.number)
                       for t in tickets or ()}
        self.left = self.ASKED

    def _graph(self, fronts) -> dict:
        from beeverforge.contracts.refs import read_entries
        from beeverforge.contracts.waiting import as_titled
        from beeverforge.runtime import circles

        graph: dict = {k: list(v) for k, v in self.board.items()}
        for i, front in enumerate(fronts):
            there = circles.key(getattr(front, "already_on_board", "") or "", self.repo)
            if there and there in self.labels:
                graph[i] = [there]           # it is that card, and waits for what that card does
            else:
                cards, _words = read_entries(getattr(front, "depends_on", None) or ())
                graph[i] = [*(b - 1 for b in getattr(front, "builds_on", None) or []),
                            *(circles.key(c, self.repo) for c in cards)]
            for title in {as_titled(self.titled[i]), as_titled(front.title),
                          as_titled(getattr(front, "completes", ""))} - {""}:
                for waiting in self.awaited.get(title, ()):
                    graph[waiting] = [*graph.get(waiting, []), i]
        return graph

    def circle(self, fronts, index: int) -> list:
        """The circle the front `index` is in — `[]` for none."""
        from beeverforge.runtime import circles

        return circles.through(self._graph(fronts), index)

    def said(self, fronts, circle) -> str:
        """The circle as its writer and the operators read it, each card with the next it needs."""
        names = [f"“{fronts[at].title.strip()}”" if isinstance(at, int)
                 else self.labels.get(at, at) for at in circle]
        return ("it is in a circle of waits: " + ", ".join(
            f"{one} needs {then}" for one, then in zip(names, names[1:], strict=False))
            + ", so none of them can be delivered first")


def _the_circle_is_mended(module, waits: _Waits, fronts, circle, requirement, author: str) -> bool:
    """Ask the breakdown's writer to say again what the cards of `circle` wait for, and take its
    answer for those cards alone — True when one of them now waits for something else. WHICH WAIT IS
    WRONG IS THE WRITER'S TO SAY: none is dropped to make the order pass. Bounded over the whole
    breakdown (`_Waits.ASKED`); an answer that changes nothing leaves the circle, and its cards are
    not filed."""
    from beeverforge.product import cards
    from beeverforge.product.role import IssueDraft, positions_of_others

    if waits.left <= 0:
        return False
    waits.left -= 1
    inside = [i for i in dict.fromkeys(circle) if isinstance(i, int)]
    harness = module._techlead_harness() if author == cards.AUTHOR_TECHLEAD else module._agent
    if harness is None:
        from beeverforge.adapters.agent import build_product

        harness = build_product(module.project)
    listed = "\n".join(
        f"{i + 1}. “{f.title.strip()}” — {f.objective.strip()[:300]} — builds_on "
        f"{json.dumps(f.builds_on)}, depends_on {json.dumps(f.depends_on, ensure_ascii=False)}"
        for i, f in enumerate(fronts))
    answer = cards.as_json(cards.in_a_room(module.project, harness, cards.DRAFT_PHASE))(
        "These cards break one requirement down, and some of them wait for each other in a circle, "
        "so none of those could ever be delivered first. Nothing is filed yet. Say again what each "
        "card OF THE CIRCLE waits for.\n\n## The circle\n\nCard "
        + f"{inside[0] + 1}: {waits.said(fronts, circle)}.\n\n"
        "Find the wait that is not real: the card whose own outcome can be done and proven before "
        "the other's work exists. Never leave out a wait the work really needs.\n\n"
        f"## The cards of this breakdown\n\n{listed}\n\n"
        f"## The requirement\n\nREQ-{requirement.number:04d} — {requirement.title}\n\n"
        f"{str(getattr(requirement, 'body', '') or '').strip()}\n\n## Answer\n\nAnswer at once "
        "with ONLY a JSON object (no prose, no code fences): {\"waits\": [{\"card\": int, "
        "\"builds_on\": [int], \"depends_on\": [str], \"because\": str}]}, one entry for each card "
        "of the circle whose waits change. `builds_on` holds positions of the list above, "
        "`depends_on` cards of the board by their number (\"#12\").")
    changed = False
    for said in (answer.get("waits") if isinstance(answer, dict) else None) or ():
        at = IssueDraft._positions([said.get("card")] if isinstance(said, dict) else [])
        if not at or at[0] - 1 not in inside:
            continue
        index, front = at[0] - 1, fronts[at[0] - 1]
        now: dict = {}
        if isinstance(said.get("builds_on"), list):
            now["builds_on"] = positions_of_others(IssueDraft._positions(said["builds_on"]),
                                                   at[0], len(fronts))
        if isinstance(said.get("depends_on"), list):
            now["depends_on"] = IssueDraft._cards_as_text(said["depends_on"])
            if now["depends_on"] is None:
                now.pop("depends_on")
        if any(getattr(front, k) != v for k, v in now.items()):
            log.info("BEEVERFORGE_PRODUCT_CIRCLE_MENDED req=%s “%s” waited for %s and now for %s — "
                     "its writer: %s", requirement.number, front.title.strip()[:80],
                     [front.builds_on, front.depends_on], now,
                     " ".join(str(said.get("because") or "-").split())[:200])
            fronts[index], changed = front.model_copy(update=now), True
    return changed


def _waited_on(draft, filed: dict, root: dict) -> int | None:
    """The front not filed that `draft` waits on (#487) — the first base, in `builds_on` order,
    that was not filed, or the front a base filed waiting itself waits on — or None."""
    for base in [b - 1 for b in getattr(draft, "builds_on", None) or []]:
        if base in filed and not filed[base].ok:
            return base
        if base in root:
            return root[base]
    return None


def _records_home(module):
    """Where the project's design records live now (`design_records.home`), read from the checkouts
    this turn already holds — told to every role that writes its cards.

    A FUNCTION OF THE MODULE'S STATE, NOT A METHOD, as `_docs_root` is and for its reason: it is
    asked of stand-ins that carry the state and none of the methods. A module that holds no
    checkout of its documentation knows nothing, and nothing is claimed."""
    from beeverforge.product import design_records

    docs = str(getattr(module.context(), "docs_path", "") or "")
    if not docs:
        return design_records.Home()
    own = str(getattr(module, "_own_source", "") or "").casefold()
    mounted = getattr(module, "_mounted_sources", None) or {}
    return design_records.home(module.project, docs_path=docs, code_path=next(
        (str(path) for repo, path in mounted.items() if repo.casefold() == own), ""))


def _on_this_board(named, by_number: dict) -> list[str]:
    """The cards of `named` this board holds, each in the board's own spelling and once."""
    found = (board_key({n: "here" for n in by_number}, n) for n in named or ())
    return list(dict.fromkeys(n for n in found if n))


def _named_left_out(named, by_number: dict, state, items) -> list[str]:
    """The cards a person named that still wait in the backlog and that `items` does not hold."""
    there = {i.ticket for i in items or ()}
    waiting = {*state.ready, *state.waiting, *state.needs_refinement, *state.parked}
    return [n for n in _on_this_board(named, by_number) if n in waiting and n not in there]


def _not_waiting(candidates: list, tickets: list, lang, *, repo: str = "") -> tuple[list, str]:
    """`(candidates, sentence)`: the queue's candidates without a card filed waiting on a front not
    filed (`queue.waiting`) nor one in a circle of waits or behind one (`runtime/circles.py`), and
    the sentence naming those left out with what they wait on — `""` when none was (#487)."""
    from beeverforge.product.queue import waiting
    from beeverforge.product.voice import queue_left_in_a_circle, queue_left_waiting
    from beeverforge.runtime import circles

    left = waiting(candidates, tickets)
    graph = circles.of_the_board(tickets, default_repo=repo)
    round_ = {t.number: circles.ahead_of(graph, circles.key(t.number, repo)) for t in candidates}
    round_ = {number: circle for number, circle in round_.items() if circle}
    candidates = [t for t in candidates if t.number not in left and t.number not in round_]
    return candidates, " ".join(filter(None, (
        queue_left_waiting(left, language=lang),
        queue_left_in_a_circle(round_, language=lang))))


def _named(result) -> str:
    """What a write made, by the name a person knows it by: "" when it made nothing with one."""
    if not getattr(result, "ok", False):
        return ""
    number = int(getattr(result, "number", 0) or 0)
    if number:
        return f"REQ-{number:04d}"
    ref = str(getattr(result, "ref", "") or "")
    return ref_label(ref) if re.fullmatch(REF_AS_WRITTEN, ref) else ""


def _because(result: WriteResult, cause: str) -> WriteResult:
    """A breakdown front not filed, with its short cause for the summary (#487)."""
    from dataclasses import replace

    return replace(result, because=cause)


def _column_on_the_read(on_board: dict | None, ref: object) -> str | None:
    """The column a board read shows `ref` in, `""` for a card shown with none, `None` for a card
    the read does not contain (or no read): the ref is looked up through `refs.board_key`, the one
    place a ref is looked up in a board read, so `dar-1` and `DAR-1` are one card and a card of
    another repository (`owner/web#3`) is never taken for a plain `3`."""
    if on_board is None:
        return None
    from beeverforge.contracts.refs import board_key

    key = board_key({k: "here" for k in on_board}, ref)
    return on_board[key] if key else None


@dataclass(frozen=True)
class _Filing:
    """What a breakdown hands `_file_one` for ONE front (#487): who asked, the breakdown's fence,
    and the whole title of the front not filed that this one waits on (`""` when none). Made anew
    per front and never changed, so the fence keeps its one job and nothing rides on it between
    two fronts. A card filed on its own (`_ALONE`) has no actor, no fence and waits on nothing."""

    by: str = ""
    fence: _Fence | None = None
    waiting_on: str = ""
    #: the refs of the cards this front builds on that WERE filed (lot 3 S2), written in its fence
    depends_on: tuple[str, ...] = ()
    #: WHO DECIDED WHAT IT WAITS FOR (#1025): the breakdown's writer — the Tech Lead, or the
    #: product role where a project keeps the breakdown its own — so every card of a breakdown is
    #: filed decided, even one that waits for nothing. "" for a card filed on its own.
    waits_by: str = ""
    #: HOW MANY ROUNDS OF THE BREAKDOWN FOLLOW THIS ONE (`ProductBreakdownWorkflow`): a front only
    #: its writer can mend is asked for again on the next while one is left, and told to the
    #: operators when none is. 0 for a filing nothing runs again — the first yes's, a direct call.
    rounds_left: int = 0
    #: the conversation the breakdown was asked in, where the operators' answer is told back
    conversation: str = ""
    #: who asked for the work, from what the breakdown staged (`confirm._whose`) — recorded with
    #: each card the breakdown opens when the requirement itself names nobody
    requester: str = ""
    #: called with the draft the review passed when it waits for other cards than the one handed in
    #: did: its writer was shown the breakdown and said which it needs. The front is then not filed
    #: (`_file_one` answers None) until the breakdown reads its place and its bases again
    written_again: Callable | None = None
    #: the review passed this very draft, and it was put off then: it is not asked again
    vetted: bool = False
    #: WHAT THE BREAKDOWN'S ONE BOARD READ SHOWED, number → column ("" for a card shown with none):
    #: the column of a card the run found is taken from it, never from another read. `None` when
    #: the board could not be read, or for a filing that read none: nothing is then placed.
    on_board: dict | None = None
    #: the cards of the requirement written from an earlier text of it (`new_text.earlier_of`): the
    #: front that is for one is written over it
    earlier: frozenset[str] = frozenset()


_ALONE = _Filing()


def _decider(author: str) -> str:
    """The name a breakdown's decision about what its cards wait for is written under (#1025)."""
    from beeverforge.contracts.ticket import PRODUCT_OWNER, TECH_LEAD
    from beeverforge.product.cards import AUTHOR_PRODUCT

    return PRODUCT_OWNER if author == AUTHOR_PRODUCT else TECH_LEAD


def _now_utc() -> str:
    """Now, ISO-8601 in UTC to the second: when a decision about a card's waits was written."""
    from datetime import UTC, datetime

    return datetime.now(UTC).replace(microsecond=0).isoformat()


@dataclass(frozen=True)
class _ByTitle:
    """A part nobody drafted a front for, as what names a front reads it."""

    title: str


def _beside_the_parts(draft, ref: str, lang: str | None) -> WriteResult:
    """A front that is none of the parts a person confirmed, and that one of them builds on: the
    card `ref` of the board, left as it is, or not filed and said — they confirmed others."""
    from beeverforge.product.voice import breakdown_said

    title = draft.title.strip()
    if ref:
        return WriteResult(ok=True, ref=ref, existed=True,
                           detail=breakdown_said("title_exists", language=lang))
    return _because(_held(breakdown_said("not_a_part", title=title, language=lang),
                          act="break a requirement into work", why="none of the parts named"),
                    breakdown_said("because_not_a_part", language=lang))


def _as_front(result: WriteResult, fronts, index: int, waits: int | None) -> WriteResult:
    """A breakdown's result, carrying its front's whole title — and, filed waiting, the whole title
    of the front it waits on and that front's position — so the summary never depends on a branch
    remembering, nor on two fronts having different titles (#487)."""
    from dataclasses import replace

    return replace(result, front=fronts[index].title.strip(),
                   waiting_on=fronts[waits].title.strip() if waits is not None else "",
                   waiting_at=waits + 1 if waits is not None else 0)


def _could_not(sentence: str, *, act: str, cause: object = "", ref: str = "") -> WriteResult:
    """The one way this module reports a write that did not happen.

    TWO AUDIENCES, TWO ARGUMENTS, AND NO WAY TO CONFUSE THEM. `sentence` is composed for the client
    and `cause` is for whoever fixes it; `cause` is never rendered into the result, and there is no
    argument that would put it there. `promote` used to answer `detail=str(exc)[:160]`, so a `gh`
    that timed out made the client's entire reply a shell argv carrying a GraphQL mutation and the
    board's own field ids — and the partial-failure line said the same thing under a pt-BR headline.

    WHY COMPOSITION RATHER THAN A FILTER. The channel does sanitise (`voice.client_safe_detail`),
    by recognising machinery SHAPES: `fatal:`, an HTTP code, a path, a `*Error` name, the delivery
    vocabulary. A shape list can only catch what it has already been shown — an argv, a JSON parse
    message, and a perfectly calm English sentence naming the repository all walk straight past it.
    It is the second line of defence, and it only gets to be the second line if a caught exception,
    or prose written for an operator, never becomes a `detail` in the first place.

    Every `except` branch in this file goes through here, and a test asserts that none builds a
    `WriteResult` of its own — the guard is structural because the next writer of a failure branch
    will not have read this docstring.

    A FAILURE, NEVER A REFUSAL (#908). The result names no `refusal` — `NOT_REFUSED`, nobody
    decided this — and there is no argument that would set one: a write that was tried and did not
    happen answers 500 `failed` over `/api/act`, with a `data.reference` that the action layer's
    own `BEEVERFORGE_PRODUCT_FAILURE_ANSWERED reference=…` line names — a prefix of its own, so
    this function's line is the only `BEEVERFORGE_PRODUCT_WRITE_FAILED` the write logs. A decision
    not to write is `_held`, or a `WriteResult` built with its word of `authoring.REFUSALS`, never
    this: a title missing or too long, a front the automatic review blocked and a card the board
    would start building on its own came through here until the review of PR #970, and answered
    500. What is left is what could not be done or could not be seen — the harness that drafted
    nothing, the store busy (`semaphore_busy`, `too_much_at_once`: retried, and built in an
    `except` branch), a board that could not say where a card starts
    (`filing_held("unread"/"undeclared")`).
    """
    log.warning("BEEVERFORGE_PRODUCT_WRITE_FAILED act=%s ref=%s — %s", act, ref or "-", cause)
    return WriteResult(ok=False, ref=ref, detail=sentence)


def _held(sentence: str, *, act: str, why: str) -> WriteResult:
    """A write the module DECIDED not to start — a front past the breakdown's budget, a front a
    card filed meanwhile stopped, a card the board would start building on its own (#536's
    `filing_held("queue")`, a decision since #908) — reported as a refusal (`NOT_WAITING`, #908),
    never as the failure `_could_not` reports, and logged as what it is (review of #586): whoever
    counts `BEEVERFORGE_PRODUCT_WRITE_FAILED` counts writes that were tried and did not happen,
    never a hold. A front that builds on one not filed is no longer held here: it is filed,
    waiting on it (#487)."""
    log.info("BEEVERFORGE_PRODUCT_WRITE_HELD act=%s — %s", act, why)
    return WriteResult(ok=False, refusal=NOT_WAITING, detail=sentence)


def _known_to(module):
    """`unfiled_waits.known_to` for the requirements `module` reads; None while they cannot be
    read, never "the product has none"."""
    from beeverforge.product.unfiled_waits import known_to

    ctx = module.context()
    return known_to(getattr(ctx, "corpus", None)) if getattr(ctx, "available", True) else None


def _parts_missing(module, number: int, tickets, *,
                   path: str = "") -> list[tuple[str, str, tuple[str, ...]]]:
    """The parts of requirement `number` (its file `path`) with no card, `(title, why, the cards
    that wait on it)`: the fronts its last breakdown left out (`unfiled.left_out`) and the titles
    cards of `tickets`, the whole board, wait on that are parts of it, whichever requirement those
    cards execute (`unfiled_waits.owner`). A ledger that cannot be read costs the reasons, said in
    the log: what the cards themselves wait on is still known."""
    from beeverforge.contracts.waiting import as_titled
    from beeverforge.product import lacking, unfiled, unfiled_waits

    out: dict[str, tuple[str, str, tuple[str, ...]]] = {}
    try:
        for kept in unfiled.left_out(module.project).get(int(number), []):
            if kept["front"]:
                # ONE A PERSON NAMED was refused by nobody: its `why` says who named it
                why = kept.get("found") or ("" if kept.get("named") else kept["why"])
                # A PART IS ITS KEY, not its words: the cards that wait on the first wording
                out[unfiled.key_of(kept)] = (kept["front"], why, ())
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.warning("BEEVERFORGE_PRODUCT_UNFILED_UNREAD project=%s req=%s (%s) — the next "
                    "breakdown is told the parts cards wait on, not why they were refused",
                    getattr(module.project, "name", "?"), number, str(exc)[:160])
    # A PART SOME CARD CARRIES BY ITS TITLE IS NOT MISSING, whatever the last breakdown said — and
    # one whose only card was given up is, as it is for the cards that wait on it
    there = lacking.cards_of(tickets, number, path)
    for part in unfiled_waits.parts_awaited(_but_another_files(tickets, number, path),
                                            known=_known_to(module)):
        if part.requirement == int(number):
            key = as_titled(part.title)
            out[key] = (out[key][0] if key in out else part.title,
                        out.get(key, ("", "", ()))[1], part.waiting)
    return [found for key, found in out.items() if key not in there
            and as_titled(found[0]) not in there]


def _but_another_files(tickets, number: int, path: str) -> list:
    """`tickets` less the cards filed from another file under requirement `number` (#490)."""
    of_it = {id(t) for t in _executing(tickets, number, path=path)}
    return [t for t in tickets or ()
            if id(t) in of_it or _cited_requirement(getattr(t, "body", "") or "") != int(number)]


def _the_waiting_are_settled(module, requirement, whole, missing, fronts, titled, results, *,
                             tracker, board) -> None:
    """The cards that waited on a part by its title wait for its card (`_the_waits_are_cards`), and
    EVERY CARD THAT SAYS IT BUILDS ON A PART NOT FILED YET, open or closed, is brought up to date
    with the part's card (`_the_sentences_are_amended`). NEVER RAISES."""
    _the_waits_are_cards(module, requirement, whole, missing, fronts, titled, results,
                         tracker=tracker, board=board)
    _the_sentences_are_amended(module, whole, tracker=tracker, board=board)


def _the_sentences_are_amended(module, whole, *, tracker, board) -> None:
    """The sentence "a part … that is not filed yet" of each card of the board that carries it,
    brought up to date when its part has a card now (`unfiled_waits.amend_by_the_platform`). The
    board is read again — the cards of this breakdown are on it — and only when some card of
    `whole` carries the sentence. NEVER RAISES: the cards of this breakdown stand, and the hourly
    round brings the rest up to date."""
    from beeverforge.contracts.waiting import title_in
    from beeverforge.product import unfiled_waits

    try:
        if not any(title_in(getattr(t, "body", "") or "") for t in whole or ()):
            return
        tickets, error = module._read_board(fresh=True, whole=True)
        if error:
            raise RuntimeError(error)
        unfiled_waits.amend_by_the_platform(module.project, tickets=tickets, tracker=tracker,
                                            board=board, known=_known_to(module))
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.warning("BEEVERFORGE_UNFILED_SENTENCE_NOT_AMENDED project=%s — the cards that say they "
                    "build on a part not filed yet were not brought up to date (%s)",
                    getattr(module.project, "name", "?"), str(exc)[:160])


def _the_waits_are_cards(module, requirement, whole, missing, fronts, titled, results, *,
                         tracker, board) -> None:
    """The cards that waited on a part by its title wait for its card, now that it has one:
    each front filed, or found on the board, is a card for the title it was drafted under, for
    the one it was filed under, and for the missing part it says it `completes` — a title it was
    given, never another. EVERY CARD THAT WAITS ON A PART OF THIS REQUIREMENT, whichever
    requirement it executes (`unfiled_waits.owner`), and every one that waits on a title this
    breakdown filed which names its requirement itself. `whole` is the board as the breakdown
    read it: where nobody waited, nothing is read again. NEVER RAISES: the cards of this breakdown
    are on the board whether or not a wait could be written, and one that was not is said in the
    log and stands."""
    from beeverforge.contracts.waiting import as_titled
    from beeverforge.product import unfiled_waits
    from beeverforge.runtime import circles

    asked = {as_titled(title) for title, _why, _cards in missing}
    # THE CARDS THAT WAIT ON A PART WAIT ON THE WORDS IT WAS FIRST RECORDED UNDER, when a person
    # named it in other words (`unfiled.key_of`)
    first_words: dict[str, str] = {}
    try:
        from beeverforge.product import unfiled

        first_words = {as_titled(e["front"]): unfiled.key_of(e) for e in
                       unfiled.left_out(module.project).get(int(requirement.number), [])
                       if e["front"] and unfiled.key_of(e) != as_titled(e["front"])}
        asked |= set(first_words.values())
    except Exception as exc:  # noqa: BLE001 — the waits on the first wording are then not settled
        log.warning("BEEVERFORGE_PRODUCT_UNFILED_UNREAD project=%s req=%s (%s) — the first words "
                    "of the parts are not known", getattr(module.project, "name", "?"),
                    requirement.number, str(exc)[:160])
    named: dict[str, list[str]] = {}
    for front, title, result in zip(fronts, titled, results, strict=True):
        if not (result.ok and result.ref):
            continue
        completes = as_titled(getattr(front, "completes", ""))
        if completes and completes not in asked:
            log.warning("BEEVERFORGE_PRODUCT_COMPLETES_UNKNOWN req=%s “%s” says it completes "
                        "“%s”, which is no part it was told is missing: no card waits for it "
                        "through that", requirement.number, title[:80], completes[:80])
            completes = ""
        for key in {as_titled(title), as_titled(front.title), completes} - {""}:
            named.setdefault(key, []).append(str(result.ref))
            if key in first_words:
                named.setdefault(first_words[key], []).append(str(result.ref))
    number, path = int(requirement.number), getattr(requirement, "path", "")
    try:
        known = _known_to(module)

        def of_it(tickets) -> list:
            """The parts cards wait on that this breakdown answers for."""
            return [p for p in unfiled_waits.parts_awaited(
                        _but_another_files(tickets, number, path), known=known)
                    if p.requirement == number
                    or (as_titled(p.title) in named and unfiled_waits.named_in(p.title, known))]

        if not of_it(whole):
            return
        tickets, error = module._read_board(fresh=True, whole=True)
        if error:
            raise RuntimeError(error)
        # A CARD FILED A MOMENT AGO IS ON THE BOARD whether or not this read lists it yet, with
        # what it waits for: a wait on it is neither "not on the board" nor blind to a circle
        listed = {canonical_ref(t.number) for t in tickets}
        tickets = [*tickets, *(_as_just_filed(r.ref, f) for f, r in
                               zip(fronts, results, strict=True)
                               if r.ok and r.ref and canonical_ref(r.ref) not in listed)]
        # …AND A CARD OF THE REQUIREMENT THAT CARRIES THE TITLE ALREADY, when it is the only one
        awaited = of_it(tickets)
        for part in awaited:
            if part.requirement == number and len(part.matches) == 1:
                named.setdefault(as_titled(part.title), list(part.matches))
        still = {canonical_ref(w) for part in awaited for w in part.waiting}
        unfiled_waits.settle(module.project, tickets, named, tracker=tracker, board=board,
                             default_repo=circles.repo_of(module.project), only=still)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.warning("BEEVERFORGE_UNFILED_WAIT_NOT_SETTLED project=%s req=%s — the cards that "
                    "wait on its parts could not be given their numbers (%s)",
                    getattr(module.project, "name", "?"), requirement.number, str(exc)[:160])


def _as_just_filed(ref: str, front):
    """The card filed at `ref` from `front`, as a read of the board would list it: its title, and
    the cards of the board it waits for."""
    from beeverforge.product.triage import Ticket

    return Ticket(number=ref, title=front.title.strip(),
                  body=with_depends_on("", front.depends_on or [], by="the breakdown"))


def _not_vetted(project, draft, why: str, lang: str | None, *, requirement=None,
                filing: _Filing = _ALONE) -> WriteResult:
    """A front the vet refused (#392). THE REVIEW'S DECISION, NOT A WRITE THAT FAILED (#908):
    nothing was tried, the review blocked the card's content — `NOT_VALID`. Logged under its own
    name, so neither `BEEVERFORGE_PRODUCT_WRITE_FAILED` nor `…_WRITE_HELD` counts it. The card is
    named WHOLE, never by a cut (#476) — a title too long by the last title drafted for it.

    SAID TO WHO CAN MEND IT (`cards.the_requesters`). A refusal that decides an open question is
    the requester's: it carries the question and the proposed answer, for the breakdown's summary
    to ask (#487). Every other refusal is the card's WRITER'S to mend, and the person who asked
    for the breakdown used to be handed it — in pt-BR, "the front (“frente”) … did not pass the
    automatic review … its proof: 1 “[ ] c”", with nothing they could do. Now, while a round of
    the breakdown is left (`filing.rounds_left`), the next round asks for the card again (`retry`,
    read by `ProductBreakdownWorkflow`); when none is, the operators are told (`ops/notice.py`, one
    notice per card a day) and the result names the notice. Either way the person reads which card
    could not be written yet, what happens next, and that they need do nothing — never the cause,
    which is the operators' to read."""
    from beeverforge.product.cards import Problem, the_requesters
    from beeverforge.product.voice import breakdown_said

    log.info("BEEVERFORGE_PRODUCT_FRONT_NOT_VETTED act=vet a requirement's card — %s", why)
    title = draft.title.strip()
    if isinstance(why, Problem) and why.kind == "title_too_long":
        # NO DRAFT WITHIN THE TITLE BOUND (#476): named by its last drafted title, whole
        title = str(why.fields.get("title") or title).strip()
    if the_requesters(why):
        asks = _asked(why)
        return WriteResult(ok=False, refusal=NOT_VALID,
                           detail=breakdown_said("not_vetted", title=title, why=why,
                                                 language=lang),
                           because=str(why), question=asks.get("question", ""),
                           proposed=asks.get("proposed", ""))
    if filing.rounds_left > 0:
        log.info("BEEVERFORGE_PRODUCT_FRONT_ASKED_AGAIN project=%s req=%s rounds_left=%d — only "
                 "its writer can mend it; the breakdown's next round asks for it again",
                 getattr(project, "name", "?"), getattr(requirement, "number", "?"),
                 filing.rounds_left)
        return WriteResult(ok=False, refusal=NOT_VALID, retry=True, found=str(why),
                           detail=breakdown_said("rewriting", title=title, language=lang),
                           because=breakdown_said("because_rewriting", language=lang))
    told = _operators_told_of(project, title, why, lang, requirement=requirement, filing=filing)
    return WriteResult(ok=False, refusal=NOT_VALID, notice=told.id, found=str(why),
                       detail=breakdown_said("operators_told", title=title, told=told.said,
                                             language=lang),
                       because=breakdown_said("because_operators_told", told=told.said,
                                              language=lang))


def _operators_told_of(project, title: str, why, lang: str | None, *, requirement=None,
                       filing: _Filing = _ALONE):
    """The operators told that a card of a requirement could not be written, with no round of its
    breakdown left (`ops.notice.notify`, which never raises): the card whole, its requirement and
    what the review found, in the product's language."""
    from beeverforge.ops import notice
    from beeverforge.product.cards import ATTEMPTS
    from beeverforge.product.voice import breakdown_said

    number = getattr(requirement, "number", None)
    seen = breakdown_said("operators_seen", title=title, why=why, language=lang, drafts=ATTEMPTS,
                          number=f"REQ-{int(number):04d}" if number is not None else "?")
    # A DEFECT OF THE FACTORY, SAID BY THE ONE WHO KNOWS: the card-writing rules are the factory's
    # own, and its own writer broke them on every round — no gesture of the person's resolves it
    return notice.notify(project, seen=seen, conversation=filing.conversation,
                         by=notice.PRODUCT, language=lang, kind=notice.DEFECT)


def _asked(why) -> dict:
    """The open question a refusal of the vet asks, and the answer it proposes (#487) — `{}` when
    the refusal is not one."""
    from beeverforge.product.cards import Problem

    return why.fields if isinstance(why, Problem) and why.kind == "open_question" else {}


def _the_door_said(moved, *, ref: str, existed: bool = False) -> WriteResult:
    """The card's door refused a move (`Transition.refused`), as a not-ok result that says what it
    is (#908): a door that could not READ the card or its board (`unread`) is a write that was tried
    and did not happen — `NOT_REFUSED`, answered 500 with a reference — and anything else the door
    says (the card's state does not admit the event, its column is one nobody maps, it belongs to
    another repository) is `NOT_WAITING`. Measured on 3a996b0a (2026-10-20): every door refusal was
    `NOT_WAITING`, and a tracker answering 503 reached the product admin as 409 `conflict` with no
    reference. Two literal branches, so the structural guard reads both words."""
    if getattr(moved, "unread", False):
        return WriteResult(ok=False, refusal=NOT_REFUSED, existed=existed, ref=ref,
                           detail=moved.refused)
    return WriteResult(ok=False, refusal=NOT_WAITING, existed=existed, ref=ref,
                       detail=moved.refused)


def _the_gate_said(why: str, *, ref: str, detail: str) -> WriteResult:
    """A merge gate's answer to a person's pass or yes, as a not-ok result that says what it is
    (#908): `not_yours` is theirs to refuse; a STATE of the gate a person can read and wait out —
    nobody waits on them, a pass is running, the job cannot hear from here, the passes are spent,
    nothing was tried, the pull request moved — is `NOT_WAITING`; an engine that could not be asked,
    an answer the deployment's refused gate key could not seal (#742), or an acceptance that could
    not be written down was tried and did not happen (`NOT_REFUSED`).
    One table for `send_back` and `accept_change`, so the two doors cannot read one word two ways.
    A word in none of them raises: `adjust.WHY` is a closed set, and a new member is said here
    before it ships."""
    from beeverforge.product import accept, adjust

    waits = {adjust.NOT_WAITING, adjust.WORKING, adjust.DEAF, adjust.SPENT, accept.UNTRIED,
             accept.MOVED}
    failed = {adjust.UNREACHABLE, adjust.KEY_REFUSED, accept.UNRECORDED}
    if why == "not_yours":
        return WriteResult(ok=False, refusal=NOT_YOURS, ref=ref, detail=detail)
    if why in waits:
        return WriteResult(ok=False, refusal=NOT_WAITING, ref=ref, detail=detail)
    if why in failed:
        return WriteResult(ok=False, refusal=NOT_REFUSED, ref=ref, detail=detail)
    raise ValueError(f"the gate said {why!r}, which is neither a state nor a failure here — one "
                     f"of {sorted(waits | failed | {'not_yours'})}")


#: What the client is told when the board cannot be read for an act about ONE card is
#: `voice.card_said("board_unreadable")`: the acts that need to find the card first (`refine`,
#: `close_card`, the removal, `correct_card`, `align_card`) say it with one voice — a third
#: hand-written copy is where wording drifts, and the one that never had a sentence at all returned
#: `read_board`'s operator prose — English, naming the repository — into the channel verbatim. It
#: lived here as a Portuguese literal until #513, so an English conversation read it in Portuguese.


def documents_of_an_import(landed: list[str]) -> list[str]:
    """What an import landed that the documents' pass reads: everything but the import's own
    record under the platform's folder — by EITHER of its names (#265), since the record is
    written under the one the context repository keeps."""
    return [p for p in landed if not namespace.is_ours(p)]


class _CorpusNoted:
    """The corpus-health note, carried on EVERY prompt this module sends — one seam, all consumers.

    `_corpus_note()` used to reach exactly one consumer: `answer()`'s `context` default. Drafting,
    the issue breakdown, both judges, refine and the queue all reasoned over the same broken
    corpus with no warning — so a draft touching a promise that exists in two live versions argued
    its conflicts from whichever file the model opened first. Every role operation already passes
    through `agent.ask` (role._ask), so the note is attached HERE rather than at N call sites a
    future consumer could forget."""

    def __init__(self, agent, note: str) -> None:
        self._agent = agent
        self._note = note

    def ask(self, *, sandbox, workspace, prompt, phase):
        return self._agent.ask(sandbox=sandbox, workspace=workspace,
                               prompt=f"{self._note}\n\n{prompt}", phase=phase)

    def __getattr__(self, name):
        return getattr(self._agent, name)


class _WatchedWrites:
    """Every write this module makes, watched — a MACHINE failure reaches the factory's board.

    A WRAPPER, NOT A REPORT AT EACH CALL SITE. Filing, refining, closing, repointing and placing a
    card each end in their own `except` branch with their own sentence for the client, and wiring
    the impediment into all of them is the "lesson learned in one file and not copied" this
    codebase has paid for repeatedly: five wirings become four, and the one nobody remembers is the
    one that fails silently. Anything written through the adapter is covered here, including a
    write somebody adds next month.

    A BUSINESS REFUSAL NEVER COMES THROUGH HERE, and that distinction is the whole worth of the
    ticket. "That card is already closed" is an answer somebody can act on in the conversation; a
    forge that raised, or that answered `False` to a placement, is the platform failing to do what
    it said it would — the only one of the two that is an operator's to fix. A board carrying both
    is a board nobody triages.

    The exception is re-raised: every caller already turns one into a sentence the client can act
    on, and reporting trouble must never change what the client hears.

    WHAT THIS GUARD RESTS ON, and it is a contract rather than a hope: an adapter write that failed
    RAISES, or answers `False` (`adapters/tracker/base.py`). It cannot detect a write that returned
    quietly having done nothing — the production tracker did exactly that for close, comment and
    body edits, so a failed close read as a clean write here, the client was told the card was
    closed, and the impediment a real failure had opened was closed by the write that never
    happened. A guard sharing the failure mode of the thing it guards is worth less than none.

    IT HAS WHAT IT WRAPS, AS FAR AS `isinstance` CAN SEE (#511). A capability is a
    `runtime_checkable` protocol beside the port (`Rankable`, `Watchable`, `Staged`), and since
    Python 3.12 `isinstance` asks for a protocol's members STATICALLY (`inspect.getattr_static`),
    which never reaches `__getattr__`. Forwarding alone therefore made every watched board a board
    that cannot rank: `reorder` asked the wrapper, heard no, and every backlog order a person
    confirmed in the conversation was answered "este quadro ainda não aceita reordenação" — on the
    three boards that rank. Asking the inner adapter at the call site would fix that one question
    and leave the next `isinstance` somebody writes against a watched adapter to fail the same
    quiet way, so `__new__` gives each wrapper a class that carries every public name its adapter
    statically has, and nothing else. Reading one is `__getattr__` — the same forward, the same
    watch — so a capability is visible AND its write still reported, and an adapter that lacks a
    member is, wrapped, still an adapter that lacks it.
    """

    #: What actually changes something — and the only evidence that CLOSES the impediment. A read
    #: coming back is the forge answering; a write landing is the capability the ticket names.
    #: `place_after` is the backlog order a person confirmed (#511), and the queue's (#512): one
    #: that lands is the capability working, and one that raised is it failing (`_MAY_BE_REFUSED`
    #: says why a refused one is neither).
    _WRITES = frozenset({"create_ticket", "comment", "close_ticket", "update_body", "update_title",
                         "add_label", "remove_ticket",
                         "remove_label", "set_assignees", "set_state", "link_child",
                         "add_item", "set_column", "place_after"})

    #: WHAT A BOARD MAY REFUSE WITHOUT BEING BROKEN: a place among the cards of a column, which is
    #: refused for a card or a neighbour that is not there. Seen live: an order that named cards of
    #: two columns had four places refused, and the operators were sent a problem card — "a write by
    #: the product agent failed" — for a capability that works, opened and closed within the hour.
    #: The refusal is the person's to hear, card by card (`reorder`, `confirm`), and it neither
    #: opens the problem nor closes one: it is not a write that landed. A placement that RAISED is
    #: a machine failure like any other.
    _MAY_BE_REFUSED = frozenset({"place_after"})

    #: What can FAIL a write. The lookup that gates one belongs here even though it changes
    #: nothing: `_file_one` and `file_defect` both ask "does this already exist?" first, so a
    #: `find_ticket` that raises means the create never ran — a write that did not happen for a
    #: machine reason, which is exactly what the ticket is for. The client is told the same thing
    #: either way, and an operator who only hears about half of them triages a board that lies.
    _WATCHED = _WRITES | frozenset({"find_ticket", "get_ticket"})

    def __new__(cls, inner, tell):
        # ONE CLASS PER SHAPE OF ADAPTER, cached: a wrapper is built on every `_board()` and
        # `_tracker()`, and the shape of a given row does not change between them.
        return super().__new__(_watched_kind(type(inner), _static_shape(inner)))

    def __init__(self, inner, tell) -> None:
        self._inner = inner
        self._tell = tell

    def __getattr__(self, name):
        attr = getattr(self._inner, name)
        if name not in self._WATCHED or not callable(attr):
            return attr

        def watched(*args, **kwargs):
            try:
                out = attr(*args, **kwargs)
            except Exception as exc:
                self._tell(False, f"{name}: {str(exc)[:200]}")
                raise
            if out is False and name in self._MAY_BE_REFUSED:
                log.info("BEEVERFORGE_PRODUCT_PLACE_REFUSED the board refused %s of %s — said to "
                         "the person, and no capability is broken", name, kwargs.get("issue", "?"))
            elif name in self._WRITES:
                # A WRITE THAT ANSWERED `False` DID NOT HAPPEN. That is how a board refuses a
                # placement, and reading a falsy answer as success is what left filed cards with
                # no column while the client was told they were queued. `is False` exactly —
                # `None` is what a comment returns, and it means nothing went wrong.
                self._tell(out is not False,
                           f"{name} recusou a escrita" if out is False else name)
            return out

        # `*args, **kwargs` HIDES WHAT THE ROW TAKES, and `tracker.base.says_delivered` reads a
        # row's `close_ticket` to know whether it can be told a close was NOT a delivery (#203).
        # `inspect.signature` follows `__wrapped__`, so the question reaches the row through this.
        watched.__wrapped__ = attr
        return watched


class _Forwarded:
    """One name a watched adapter has, put ON THE CLASS so a static lookup finds it (#511).

    Reading it is reading `_WatchedWrites.__getattr__`: the same forward and, for a write, the same
    watch. All it adds is that the name is THERE before anything runs."""

    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    def __get__(self, watched, owner=None):
        return self if watched is None else watched.__getattr__(self.name)


def _static_shape(inner) -> tuple[tuple[str, bool], ...]:
    """Every public name `inner` has without running any of its code, and whether it is `None` —
    what `isinstance` against a `runtime_checkable` protocol reads of it (`getattr_static`).

    `None` IS KEPT AS `None`, because the protocol reads it that way: a method set to `None` is a
    row saying it does not do that, and a forward standing in its place would claim it does."""
    import inspect

    names = {name for klass in type(inner).__mro__ for name in vars(klass)}
    try:
        names |= set(object.__getattribute__(inner, "__dict__"))
    except AttributeError:  # a row with `__slots__` keeps its names on the class
        pass
    shape = []
    for name in sorted(n for n in names if not n.startswith("_")):
        try:
            shape.append((name, inspect.getattr_static(inner, name) is None))
        except AttributeError:
            continue
    return tuple(shape)


@functools.lru_cache(maxsize=256)
def _watched_kind(row: type, shape: tuple[tuple[str, bool], ...]) -> type:
    """The `_WatchedWrites` class for one shape of adapter — see the class's #511 paragraph."""
    return type(f"_WatchedWrites[{row.__name__}]", (_WatchedWrites,),
                {name: None if absent else _Forwarded(name) for name, absent in shape})


def _bound_answer(module, answer: ProductAnswer) -> ProductAnswer:
    """The reading's confidence, set by what its evidence checks out against (#33 slice 7): the
    bundle mounted for the role and the corpus — never the model's own certainty. A "works like
    this" the bundle cannot back carries the caveat in the client's voice, because the person
    decides on it. A module-level function, and defensive about `module`: the bound is a
    measurement about the reply and must never cost it — a double standing in for the module in
    a test, or a bundle that will not read, leaves the answer as it was."""
    reading = getattr(answer, "reading", None)
    if not getattr(answer, "ok", False) or reading is None:
        return answer
    from beeverforge.product.reading import BAIXA, bound
    from beeverforge.product.voice import reading_caveat, stale_caveat
    try:
        # every source's bundle (#268); a double that only knows the one folder still bounds by it
        okf = getattr(module, "_okf_dirs", None) or getattr(module, "_okf_dir", None)
        bundle_dir = okf() if callable(okf) else None
        corpus = getattr(module.context(), "corpus", None)
        # AND THE TURN'S CHECK (#268 slice 3, ADR-0052 D20): a concept whose code moved since it
        # was published is stale, whatever the manifest says; a reading that stands on code it
        # opened, and cites no concept, is medium — both from what this turn mounted
        look = getattr(module, "sight", None)
        sight = look() if callable(look) else None
        broken = sight.broken_titles if sight is not None else ()
        code = _code_read(module, reading, sight)
        bounded = bound(reading, bundle_dir=bundle_dir, corpus=corpus, broken=broken,
                        code_read=len(code))
    except Exception:  # noqa: BLE001 — the bound is a measurement about the reply, never the reply
        log.warning("could not bound the reading", exc_info=True)
        return answer
    text = answer.text
    language = getattr(getattr(module, "project", None), "language", None)
    if getattr(answer, "is_misuse", False) and bounded.confidence == BAIXA:
        text = (text.rstrip() + "\n\n" + reading_caveat(language=language)).strip()
    # A STALE DESCRIPTION IS NAMED IN THE ANSWER, never used as current (D20): whatever the reply
    # made of it, the person reads that the description it rested on is out of date
    stale = [c for c, verdict in (bounded.verified.get("concepts") or {}).items()
             if verdict == "stale"]
    if stale:
        text = (text.rstrip() + "\n\n" + stale_caveat(stale, language=language)).strip()
    return answer.model_copy(update={"reading": bounded, "text": text})


def _code_read(module, reading, sight) -> list[tuple[str, str]]:
    """The code files a reading says it opened that lie in a source this turn mounted —
    `(repo, path)` — and nothing else (`sight.where_read`)."""
    if sight is None or not getattr(reading, "code", None):
        return []
    from beeverforge.product.sight import where_read

    root = getattr(module, "_combined", None)
    return where_read(reading.code, root=Path(root) if root else None, mounts=sight.mounts)


#: The stream reader cuts a pulse's target at this many characters (`stream._target_of`). A path
#: that long may have been cut, and a cut path names another file or none, so it is not read as one.
_STREAM_TARGET_CAP = 200


def _opened_in_stream(harness: str, raw: str) -> list[str]:
    """The files a harness's own stream says the turn READ — by intent, on the harnesses whose
    stream is read (`stream.pulses_of`; `trajectory.intent_of`), `[]` on the others. What a harness
    reads through its shell is not seen here, nor a path the reader cut; the reply's evidence names
    those."""
    if not raw or not harness:
        return []
    from beeverforge.adapters.agent.stream import TOOL, pulses_of
    from beeverforge.observability.trajectory import READ, intent_of

    try:
        pulses = pulses_of(harness, raw) or []
    except Exception:  # noqa: BLE001 — a stream that will not read costs this list only
        log.info("could not read the %s stream for the files it opened", harness, exc_info=True)
        return []
    return [p.target for p in pulses if p.kind == TOOL and p.target
            and len(p.target) < _STREAM_TARGET_CAP and intent_of(p.name) == READ]


def _signal_gaps(module, answer) -> list[tuple[str, str]]:
    """Code this turn read that no concept covers, asked of the knowledge pipeline — the
    `no-concept` signal (ADR-0052 D22, #268 slice 3). Returns the requests that were NEW.

    WHAT THE TURN READ is what the reply's evidence says it opened and what the harness's own
    stream says it read, mapped to a source this turn mounted (`sight.where_read`) — nothing outside
    `sources:`. WHAT NO CONCEPT COVERS is the knowledge gate's own verdict against that source's
    bundle (`sight.uncovered`): a test or a config file its kind excuses, a file the inventory never
    saw and a source with no bundle at all are not signalled.

    THE ROLE NEVER WRITES THE BUNDLE. The request goes to the pipeline's inbox
    (`knowledge/requests.py`) — the repository, the path and a fixed sentence, never the question or
    who asked — deduplicated by the gap's own key, and the pipeline takes it at its next refresh.

    A module-level function, and defensive about `module`, for `_bound_answer`'s reason: a stand-in
    that carries no sight signals nothing. Never raises: a signal is a measurement about the
    answer, and it must never cost it."""
    if not getattr(answer, "ok", False):
        return []
    from datetime import UTC, datetime

    from beeverforge.knowledge import requests as asked
    from beeverforge.product import sight as seen

    try:
        sight = _the_sight(module)
        if sight is None:
            return []
        root = getattr(module, "_combined", None)
        reading = getattr(answer, "reading", None)
        said = list(getattr(reading, "code", None) or [])
        opened = _opened_in_stream(getattr(answer, "harness", "") or "",
                                   getattr(answer, "raw", "") or "")
        read = seen.where_read([*said, *opened], root=Path(root) if root else None,
                               mounts=sight.mounts)
        dark = seen.uncovered(read, sight)
        if not dark:
            return []
        project = getattr(module, "project", None)
        inbox = asked.inbox_for(project)
        at = datetime.now(UTC).isoformat()
        new = [(repo, path) for repo, path in dark
               if asked.request(inbox, repo=repo, path=path, at=at)]
        log.info("BEEVERFORGE_KNOWLEDGE_GAP_SIGNALLED project=%s read=%d uncovered=%d new=%d %s",
                 getattr(project, "name", "?"), len(read), len(dark), len(new),
                 ", ".join(f"{r}:{p}" for r, p in dark)[:400])
        return new
    except Exception:  # noqa: BLE001 — a signal is a measurement, never the answer
        log.warning("could not signal what the turn read that no concept covers", exc_info=True)
        return []


def _as_decided(number: int, decision: str, settles=()) -> str:
    """A decision as the product's semaphore compares it with what was saved moments ago: the same
    words that now CLOSE questions are another write, or the questions would stay open behind "it
    was already recorded"."""
    closes = " | ".join(str(q) for q in settles or ())
    return f"REQ-{number:04d}: {decision}" + (f" (answers: {closes})" if closes else "")


def _not_the_requester(cfg, *, actor: str, requester: str, language=None, project=None) -> str:
    """The sentence refusing a second yes given by somebody other than the requester — or "" when
    the yes may proceed (ADR-0047 §4).

    THE REQUESTER OWNS THE SECOND YES. `may_act` says who may WRITE at all; this says whose
    promise it is. An admin who did not ask is let through only when the deployment's
    configuration says so (`product.accept_on_behalf`), and a requirement nobody is recorded as
    having asked for has nobody to defer to — where "nobody" is `corpus.requester_identity`'s
    reading of the field, by shape, and NOT a list of phrases. The first version of this gate
    kept such a list, five phrases long, and `brownfield.py` wrote a sixth: every `observed`
    requirement became one no actor could ever accept, and the only way out was switching §4 off
    for the whole product (#70, found in review)."""
    from beeverforge.product.voice import only_the_requester_accepts

    who = requester_identity(requester)
    if not who:
        return ""
    if (actor or "").strip().strip("<@>") == who:
        return ""
    if getattr(cfg, "accept_on_behalf", False):
        return ""
    # A REQUESTER WHO CANNOT ACCEPT HAS NOBODY TO DEFER TO (#1012, ADR-0047 §4 amended). A person
    # off the allowlist records their own request as `proposed` (`propose(on_own_behalf=True)`);
    # accepting is an admin's act, and the requester can never give it. Without this the
    # requirement would wait for a yes nobody could give — the admin refused for not being the
    # requester, the requester refused for not being an admin.
    if project is not None and not may_act(project, who):
        return ""
    return only_the_requester_accepts(requester=who, language=language)


def awaiting_of(requirement) -> str:
    """Whose acceptance a card opened from this requirement awaits — "" once it is a promise.
    The requester's own name when the requirement recorded one, else the role's word for them —
    and a placeholder or a sentence in that field is not a name (`requester_identity`), or the
    card would read "awaiting unrecorded's acceptance"."""
    if getattr(requirement, "is_promise", False):
        return ""
    asked_by = getattr(requirement, "asked_by", "")
    return asked_by if requester_identity(asked_by) else "the requester"


class ProductModule:
    """One project's product module: the corpus it reasons over, and the actions it may take."""

    #: THE PLAN THE ROLE LAID OUT IN THIS TURN'S CONVERSATION, rendered (#485): told by the engine
    #: to `answer`, handed to the role `_role` builds; "" for none — a class default, so a module
    #: built without `__init__` builds its role as before
    _plan_block: str = ""

    def __init__(self, project, *, token: str | None = None, context: ProductContext | None = None,
                 agent=None, tracker=None, board=None, via: str = "api",
                 card_judge=None, techlead_agent=None) -> None:
        self.project = project
        #: WHERE the actor of every write below is speaking from. Provenance, never permission —
        #: `authz.may` compares the id against the allowlist and never reads this. It exists
        #: because it used to be one vendor's name as a constant inside `may_act`, and the moment
        #: the role gained a second transport (#98) that constant became a false statement in the
        #: one record that says who authorised a change to a client's requirements. Defaulted to
        #: `api`, the core's own name for a caller of its interface (#266 slice 6): the vendor it
        #: used to default to is an add-on, which says its own name.
        self._via = via
        self._token = token
        self._context = context
        self._agent = agent
        #: THE TECH-LEAD'S HARNESS when a module is handed one (flow v2 S3): what writes a
        #: requirement's cards under `cards.author: techlead`. Handed nothing, a module handed an
        #: `agent` uses that one for the cards too (its double answers every prompt alike), and one
        #: handed neither builds the tech-lead's own (`build_asker(role="techlead")`).
        self._techlead_agent = techlead_agent
        #: adapters supplied at CONSTRUCTION, for the same reason `context` and `agent` can be:
        #: the operations that write must be drivable without a forge behind them. These are the
        #: module's own — `_tracker`/`_board` watch them — unlike one handed in at a call site.
        self._given_tracker = tracker
        self._given_board = board
        #: THE CARD JUDGE A MODULE HANDED A HARNESS USES (#383, review of #390), a callable prompt →
        #: text. Declared here, never an attribute found by `getattr`: the card loop's rule is that
        #: nothing is filed unjudged without saying so, and a judge that defaulted to "none" through
        #: an undocumented attribute was a second, silent way to do exactly that. None means FLOOR
        #: ONLY and is said in the log each time; production hands neither this nor `agent` and
        #: judges on the reviewer's axis (`cards.build_judge`).
        self._handed_card_judge = card_judge
        self._board_tickets: list = []
        self._board_read_empty = False   # a board read that found no card, kept (`_board_cards`)
        #: THE TURN'S REGISTER FOR ITS PARKED CARDS (#482), set by the turn's setup from who speaks
        #: (`parked.register_of`); empty until then, which `_hand_the_role_its_parked` reads as a
        #: client's
        self._parked_register: str = ""
        #: THE PARKED CARDS READ THIS TURN (#482), by whether the diagnosis was read: the role is
        #: built more than once per turn, and each build re-reading them spent the tracker's quota
        self._parked_read: dict[bool, dict | None] = {}

    @property
    def token(self) -> str | None:
        """The forge credential, resolved the same way every other worker-side path resolves it.

        Defaulted HERE rather than at each call site because both real entry points — the Slack
        handler and the scheduled sweep — construct this with no token, and a documentation repo is
        private. Without a credential the clone fails, the module reports itself unavailable, and
        the role answers "I can't see the requirements" to every single message while every test
        passes: the tests hand it a checkout directly."""
        if self._token is None:
            from beeverforge.credentials import deployment_forge_token, forge_token_for

            self._token = (forge_token_for(self.project)
                           or deployment_forge_token(self.project) or "")
        return self._token or None

    def _clone_url(self, repo: str) -> str:
        """The URL that clones `repo` for THIS project — asked of the forge, never spelled here.

        EIGHT CALL SITES IMPORTED `runtime.fargate.entrypoint.clone_url`, which says `github.com`
        as a literal: the documentation checkout, the source checkout behind every conversation,
        and the six writers (propose, accept, drop, record a decision, record a fact, baseline).
        On an Azure Repos deployment every one of them addressed a host the client does not use.
        The documentation one is the expensive half — with no corpus the module reports itself
        unavailable, so a client whose product IS on Azure gets "não consigo ver os requisitos" to
        every message, for ever, with the wrong host named nowhere in the answer.

        ONE HOME rather than eight edits, for the reason this file states about impediments and
        placements: eight wirings become seven, and the one nobody remembers is the one that fails.

        `clone_url_for` also decides the CREDENTIAL, and that is not a detail on this path.
        `self.token` resolves through `forge_token_for`, so on an Azure project it is the Azure
        PAT and on a GitHub project the GitHub one — and the forge registry's Azure row refuses an
        ambient token outright, minting its own. Passing `self.token` here is therefore an offer,
        not an instruction, which is exactly what that row was built for.

        RAISES on an unknown forge, deliberately, like `build_forge`: a clone aimed at the wrong
        host fails as a 404 about a missing repository, which sends somebody hunting a permissions
        problem. Every caller below is already inside the `try` that turns trouble into a sentence
        for the client."""
        from beeverforge.adapters.forge.registry import clone_url_for

        return clone_url_for(self.project, repo, token=self.token)

    def _forge_kind(self) -> str:
        """Which forge this deployment runs — read from the registry, through the seam.

        The product module's pull-request path is `gh`, and `gh` is one vendor's command line. The
        callers below hand it this so it can REFUSE on any other vendor instead of exporting this
        project's credential to github.com (`authoring.gh_runner`)."""
        from beeverforge.adapters.forge.registry import forge_kind

        return forge_kind(self.project)

    def _forge(self):
        """The project's forge adapter — what the authoring writers read the DOCS repository with.

        THE PORT GREW A READ SIDE AND THIS IS WHERE IT ARRIVES (#97). `authoring.py` asked
        github.com two questions on every proposal — which `req/*` branches exist, and whether this
        one was ever proposed — by shelling out to `gh`, so on an Azure Repos deployment both were
        refused (correctly: the alternative was exporting that project's Microsoft credential to
        GitHub) and both answered "". An empty answer to the first mints a requirement number
        against a board nobody read; an empty answer to the second opens a second pull request for
        work already proposed. `list_branches` and `pr_for_head` take a REPOSITORY, which is the
        whole reason they can serve here at all — `push_remote()` and its siblings are bound to
        `self.repo`, the source code, and the documentation is a different repository.

        `token=self.token` is an OFFER, exactly as it is at `_clone_url`: `forge_token_for` resolves
        this project's own credential, and the registry's Azure row refuses an ambient token
        outright and mints its own from the variable the project names. Passing it is right for the
        GitHub rows and harmless for the others by construction.

        RAISES on an unknown forge, like `build_forge` and `_clone_url`: every caller below is
        inside the `try` that turns trouble into a sentence for the client, and a forge that cannot
        be built must not degrade into "there are no branches"."""
        from beeverforge.adapters.forge.registry import build_forge

        return build_forge(self.project, token=self.token)

    def _docs_url(self) -> str:
        """Where a HUMAN opens the documentation repository — "" when the forge cannot say.

        `authoring._repo_url` used to answer this, and it was provider-aware in APPEARANCE only: it
        read `GH_HOST`, so an Azure deployment that set that variable produced
        `https://dev.azure.com/<repo>`, which addresses nothing at all, and one that did not
        produced a github.com link to a repository that may belong to somebody else. It is printed
        into the `## Source` block of every card the product role files — the one line that makes
        an authored issue auditable — so a wrong link there is worse than no link.

        DERIVED FROM THE FORGE'S OWN CLONE URL rather than from a new adapter method, because a
        clone URL already carries the three things that differ per provider: the host, the path
        shape, and Azure Repos' extra `/{project}/_git/` segment that GitHub has no equivalent of.
        Asked WITHOUT a credential (`token=None`) — this string is published on a client's board.

        `build_forge` rather than `clone_url_for`: that wrapper deliberately lets the ADAPTER's own
        credential win over the caller's, which is right for a clone and exactly wrong here. The
        `@` check below is the guard that makes that sentence checkable rather than merely stated —
        a userinfo section in a published URL is a secret on a board, and nothing downstream would
        ever notice it."""
        import re as _re

        repo = self.context().link.docs_repo
        if not repo:
            return ""
        try:
            from beeverforge.adapters.forge.registry import build_forge

            url = build_forge(self.project).clone_url(repo, token=None)
        except Exception as exc:  # noqa: BLE001 — no link is survivable; a wrong one is not
            log.warning("product: cannot build a documentation URL for %s (%s) — the cards it "
                        "files will name the repository without linking to it",
                        getattr(self.project, "name", "?"), exc)
            return ""
        if not _re.match(r"https?://", url):
            # NOT AN ADDRESS A PERSON CAN OPEN (#662). The local row's clone URL is a path on this
            # machine, and as a link it wrote the operator's home directory onto every card; a
            # `file://` or an ssh address opens nothing from a board either. The card names the
            # repository as plain text instead.
            return ""
        authority = url.split("://", 1)[-1].split("/", 1)[0]
        if "@" in authority:
            log.error("BEEVERFORGE_PRODUCT_DOCS_URL_HAS_A_CREDENTIAL project=%s — the forge "
                      "answered a "
                      "URL carrying userinfo and this is written onto a client's board; dropping "
                      "the link rather than publishing it",
                      getattr(self.project, "name", "?"))
            return ""
        return _re.sub(r"\.git$", "", url)

    # ---- state ------------------------------------------------------------------------------

    def context(self, *, refresh: bool = False) -> ProductContext:
        """The loaded corpus, or the reason there isn't one. Cached per instance: one Slack message
        should not re-sync the documentation repo three times."""
        if self._context is None or refresh:
            self._context = load_product_context(self.project, token=self.token)
            # THE SEAM FOR "SHE CANNOT SEE THE PRODUCT", and it is here rather than at the eight
            # `if not ctx.available` branches for the reason this codebase keeps relearning: eight
            # wirings become seven, and the one nobody remembers is the one that fails. This is the
            # single place the answer is produced.
            #
            # It also makes an existing sentence TRUE. `voice._UNAVAILABLE` has always ended with
            # "Já avisei o time." — and until this line nothing told anybody: the corpus failed, a
            # warning went to a log nobody reads, and the client was told a colleague had been
            # alerted who did not exist.
            _tell_the_factory(self.project, _IMP_CORPUS,
                              (self._context.reason or "")[:400] or "sem motivo declarado",
                              ok=bool(self._context.available))
        return self._context

    def _corpus_changed(self, result: WriteResult) -> WriteResult:
        """Forget what was read BEFORE this module's own write — and hand the result straight back.

        A module answers from a context loaded once per Slack message, which is right: one message
        must not re-sync the documentation repo three times. It stops being right the moment the
        module WRITES to that repo, because everything after the write is then answered from the
        version before it.

        THIS IS WHAT WOULD HAVE MADE THE AUTOMATIC BREAKDOWN A NO-OP IN PRODUCTION WHILE PASSING
        EVERY TEST. `break_down` refuses anything that is not yet a promise, and it asks the cached
        corpus — where the requirement the client had just agreed to was still `proposed`. Every
        acceptance would have answered "this is not a promise yet" about the promise it had
        made one line earlier, and no unit test with a stubbed module would ever have seen it.

        Wrapped around the write rather than written after it, so the invalidation cannot be left
        out of the next act that changes the corpus: the value has to pass through here to be
        returned at all. Only a successful write invalidates — a refused one changed nothing, and
        throwing the context away would buy a repo sync for nothing.
        """
        if result.ok and not result.existed:
            self._context = None
        return result

    @property
    def available(self) -> bool:
        return self.context().available

    def health(self) -> str:
        return self.context().health()

    def _cannot_see_the_product(self) -> WriteResult:
        """Every write's first refusal: the corpus could not be loaded, so nothing may be written
        against it.

        `ProductLink.reason` IS NOT THAT SENTENCE, and nine branches returned it as one. It is an
        operator's paragraph — "the source repo claims its documentation lives in 'x/y', but this
        deployment authorizes 'a/b'… Fix `docs_repo` in the source repo's
        `.beeverforge/project.yaml`" —
        addressed to somebody with a checkout, and it went to a client who has neither. `voice`
        already holds the client's half of this exact fact and takes the diagnosis as a separate
        argument, which is the same split `_could_not` makes one layer down.
        """
        from beeverforge.product.voice import unavailable

        reason = self.context().reason
        return _could_not(unavailable(reason_for_team=reason,
                                      language=getattr(self.project, "language", None)),
                          act="read the requirements", cause=reason)

    def _techlead_harness(self):
        """The model that writes a requirement's cards when the tech-lead is their author: the one
        handed to this module, else — for a module handed only an `agent` — that agent, else the
        project's tech-lead harness on the judging axis (read-only `ask()`)."""
        if self._techlead_agent is not None:
            return self._techlead_agent
        if self._agent is not None:
            return self._agent
        from beeverforge.adapters.agent import build_asker

        return build_asker(self.project, role="techlead")

    def _role(self, *, pending: str = "", intake: str = "", author: str = "") -> ProductRole:
        """The product role over the harness the conversation asks — or, for `author="techlead"`,
        the same role over the tech-lead's harness reading its own instructions
        (`techlead_cards.md`), which is how a requirement's cards are drafted."""
        from beeverforge.product import cards

        writing = author == cards.AUTHOR_TECHLEAD
        agent = self._techlead_harness() if writing else self._agent
        if agent is None:
            from beeverforge.adapters.agent import build_product

            agent = build_product(self.project)
        note = self._corpus_note()
        if note:
            # corpus health travels with EVERY operation, not just answer() — see _CorpusNoted
            agent = _CorpusNoted(agent, note)
        cfg = getattr(self.project, "product", None)
        # THE FACTS, AS FILES, BEFORE THE PROMPT DESCRIBES THE WORKSPACE (#33): written here so
        # `mounted()` below can report the door only when it is really on disk.
        self._facts_dir = self._write_facts()
        role = ProductRole(agent, corpus=self.context().corpus,
                           project_name=getattr(self.project, "name", "") or "",
                           language=recorded(self.project),
                           spoken=getattr(self.project, "language", "") or "",
                           pending_proposal=pending,
                           intake=intake,
                           agent_name=getattr(cfg, "agent_name", "") or "",
                           domain=self.context().domain,
                           # the board this module ALREADY read, handed over rather than fetched
                           # again from inside the box (ADR-0017's shape: inject, don't explore)
                           # ONE RECORD PER CARD, not two parallel dicts. It used to be
                           # `board=self._board_columns()` plus `titles={...self._board_tickets}`,
                           # which worked only because Python evaluates keyword arguments left to
                           # right: the first call is what POPULATES `_board_tickets` for the
                           # second. Reorder the two lines and every title silently disappears.
                           #
                           # And the split is what let a card reach the prompt as an IDENTITY with
                           # no QUALIFIER: neither dict carries `state` or `state_reason`, so the
                           # rule that closed-is-not-delivered had nothing to read on this surface.
                           cards=self._board_cards(),
                           # each agreed requirement's breakdown, as the engine lists the running
                           # ones (#563 slice 18e) — the cards are read off the board above
                           breakdowns=_breakdowns_of(self.project),
                           # what is REALLY readable — the prompt describes it instead of
                           # asserting access the runtime may not have provided
                           mounted=self.mounted(),
                           # the situation now, from the model the pack above was written from
                           # (#267 slice 2) — None for anything but an answer to somebody
                           briefing=_the_briefing(self),
                           # every source of the product, the missing ones with why, and each
                           # one's checked module map; the documents the onboarding wrote (#268)
                           mounts=self.mounts(),
                           prompt_role="techlead_cards" if writing else "product",
                           onboarding=self.onboarding(),
                           # the map checked against the code this turn mounted, what is stale and
                           # blind, and the capabilities (#268 slice 3)
                           sight=_the_sight(self),
                           # THE ROLE'S OWN SEARCH, `[[BUSCA: …]]` (#269 slice 2) — offered only to
                           # an answer whose facts pack is on disk, where its hits are written
                           search=(getattr(self, "_search_for_the_role", None)
                                   if _may_search(self) else None))
        # THE LOOKUP FILES the lean prompt sends the role to (lot 6, slice 2): the requirements
        # index, the glossary, the capabilities, the acts' procedures. Written beside the pack the
        # role was just told about; when they could not be, the role carries what it always did.
        if getattr(self, "_facts_dir", None) and not writing:
            from beeverforge.product import facts as _facts

            role.lookup_written = _facts.add_lookup(Path(self._facts_dir), role.lookup_files())
        # WHICH CARDS ARE PARKED (#482): the board's column alone read a parked card as "In
        # progress"
        _hand_the_role_its_parked(role, self, register=getattr(self, "_parked_register", ""))
        _hand_the_role_its_states(role, self)
        # WHAT HOLDS THE PRODUCT, right after the parked cards: the engine's list is read once
        role.blocked = blockers_told.for_the_role(self)
        # THE PLAN IT LAID OUT IN THIS CONVERSATION (#485), as the engine told it
        role.plan = getattr(self, "_plan_block", "")
        # WHERE THIS PROJECT'S DESIGN RECORDS LIVE, for an answer and for the cards it writes
        # — and, for an answer, with everything else nobody is asked for (`known`)
        facts = known.of(self)
        role.records_rule, role.known_rule = facts.home.rule(), facts.rule()
        return role

    def _search_for_the_role(self, queries: list[str], round_: int) -> str:
        """The role's `[[BUSCA: …]]` searches of one round (#269 slice 2): run with the turn's
        scope, written as `found/search-<round>.md` in the pack the role reads — through the
        pack's withholdings — and the note the next round's prompt carries."""
        from beeverforge.product import facts
        from beeverforge.product.index import retrieval
        from beeverforge.product.model import Names, finish

        into = getattr(self, "_facts_dir", None)
        audience, conversation, own = _the_search_scope(self, getattr(self, "_combined", None))
        founds, text = retrieval.for_the_role(self.project, queries, round_=round_,
                                              audience=audience, conversation=conversation,
                                              own=own)
        model = vars(self).get("_product_model")
        names = Names(getattr(model, "people", ()) or (),
                      speaker=str(getattr(self, "_facts_for", "") or "") if own else "")
        name = f"{retrieval.FOUND_DIR}/search-{round_}.md"
        if not into or not facts.add_file(Path(into), name, finish(text, names)):
            return ("The search you asked for ran, and its hits could not be written as a file "
                    "for you — answer from what you have, and say what you could not look up.")
        counts = "; ".join(f"`{' '.join(q.split())[:80]}` — {len(f.hits)} hit(s)"
                           + (" (by exact words, metadata and date only)" if f.degraded else "")
                           for q, f in zip(queries, founds, strict=True))
        return (f"Round {round_}: the engine searched the product's memory for {counts}. The hits, "
                f"each with where it is, its date and how it was read, are in "
                f"`{Path(into).name}/{name}` — open it.")

    def _write_facts(self):
        """The board whole, the open loops and the decisions register, as files in the
        workspace root (`product/facts.py`, #33) — or None, honestly, when they could not be.

        ONE LOG LINE PER PASS WITH THE COUNTS. The manifest's gaps are the measurement #33 asks
        for — how often the role needs a fact nobody gathered — and a number that lives only in
        a file inside a worktree is a number nobody can add up."""
        from beeverforge.product import facts

        self._workspace()
        root = getattr(self, "_combined", None)
        if not root:
            return None
        # WHAT A KNOWLEDGE SOURCE FINDS FOR THIS MESSAGE (ADR-0052 D15), when a deployment switched
        # one on: searched from here, beside everything below, so its bound is spent while the rest
        # of the pack is gathered; off, nothing is read, asked or started
        _the_knowledge_search(self)
        name = getattr(self.project, "name", "") or ""
        seen_here = functools.partial(_loops_seen_in, self.project,
                                      str(getattr(self, "_conversation", "") or ""))
        read_model = _the_read_model(self, root)
        # THE CHAIN WALKS THE MODEL (#268 slice 3): handed in only when there is one to hand in,
        # so a pass that answers nobody writes the pack it always wrote
        chain = _the_chain(self, read_model)
        # WHAT THE ENGINE FOUND IN THE PRODUCT'S MEMORY FOR THIS MESSAGE (#269 slice 2), written
        # with the rest of the pack and through the same withholdings
        found, found_gaps = _the_search_before_the_turn(self, root)
        # WHAT THE MESSAGE CARRIED (#336): each file's reading beside what the search found, and
        # through the same withholdings; an image is written as itself once the pack stands
        attached, images = _the_attachments(self)
        # …AND WHAT IT HAD FOUND BY ITS BOUND: one file beside what the engine found, or one gap
        known, known_gaps = _the_knowledge_found(self)
        found = {**found, **attached, **known}
        files, gaps = facts.gather(name, self._board_cards(), read=seen_here,
                                   written=_the_yeses_here(self),
                                   **({"chain": chain} if chain else {}),
                                   **({"found": found} if found else {}), **read_model)
        into = facts.write_facts(Path(root), files=files,
                                 gaps=[*gaps, *found_gaps, *known_gaps, *_the_view_s_gap(self)])
        # WHAT THIS PASS'S PACK SAYS OF A KNOWLEDGE SOURCE — its file or its one line — so the
        # prompt names the file for this pack alone (`mounted`): an answer's pack, and a draft's
        # or a judgement's after it in the same turn, which carry the same file; never a pass in a
        # turn that searched nothing
        self._knowledge_said = bool(into) and bool(known or known_gaps)
        for image, data in images if into else ():
            if not facts.add_image(into, image, data):
                self._attached_listed = [
                    {**line, "file": "", "said": "could not be put in front of you"}
                    if line.get("file") == image else line
                    for line in getattr(self, "_attached_listed", [])]
        log.info("BEEVERFORGE_PRODUCT_FACTS project=%s files=%d gaps=%d written=%s",
                 name, len(files), len(gaps), "yes" if into else "no")
        return into

    def _read_board(self, *, token: str | None = None, fresh: bool = False,
                    whole: bool = False):
        """`(tickets, error)` — THE board read of this module, and the one place a failed one
        becomes an impediment.

        Every operation here that looks at the board comes through this: the column lookup behind
        every conversational answer, the queue proposal, the triage, a refinement, an alignment,
        the orphan sweep. Reporting the failure at each of them is the shape that has already cost
        this codebase six repairs — so the report lives at the read, not at its callers.

        `voice._UNAVAILABLE` and the queue's own refusals end with "Já avisei o time." Until this
        line nothing told anybody: the board failed, a log line nobody reads recorded it, and the
        client was told a colleague had been alerted who did not exist."""
        from beeverforge.product.board import read_board

        # `whole`: every card, for a reader that says which cards can go, or looks for ONE of them
        # or for those of a requirement — a card last touched before the newest 300 is on the board
        # like the others, and "there is no such card" was said of it
        tickets, error = read_board(self.project, token=token or self.token, fresh=fresh,
                                    **({"limit": 0} if whole else {}))
        self._board_was_read(error)
        return tickets, error

    def _board_was_read(self, error: str) -> None:
        """Opened when the board cannot be read, closed by the next read that works (ADR-0021).

        Called directly by the one reader that does not come through `_read_board` —
        `parked_with_diagnosis` reads inside board.py and returns the same `error` string."""
        _tell_the_factory(self.project, _IMP_BOARD,
                          (error or "")[:400] or "sem motivo declarado", ok=not error)

    def _write_outcome(self, ok: bool, detail: str) -> None:
        """A write that failed for a MACHINE reason — never for a business rule (`_WatchedWrites`).

        Closed by the next write that works, so an operator who fixed it silently and a fix that
        never happened do not look alike."""
        _tell_the_factory(self.project, _IMP_WRITE, detail, ok=ok)

    def _board_cards(self) -> list | None:
        """The board as the role sees it — WHOLE TICKETS, read lazily when the sweep has not run.

        `None` means the read FAILED, and that distinction is load-bearing: an earlier version
        returned None whenever `_board_tickets` was empty — which is EVERY conversational message,
        since the channel builds a fresh module per message. The prompt then said "the board could
        not be read just now", so Nina told clients she could not see a perfectly readable board:
        "não olhei" and "não consegui" colliding, this time in her own mouth. The read is one
        paginated query (1 GraphQL point) behind the snapshot cache, so a conversation affords it.

        TICKETS AND NOT TWO DICTS. This used to hand over `{number: column}` and, separately,
        `{number: title}`. Both of those are IDENTITY WITHOUT QUALIFIER: neither carries `state`
        or `state_reason`, so the surface that talks to the client had no way to tell a card closed
        as delivered from one closed as `not_planned` — while the sweep, reading these very same
        objects, has had that rule since eleven cards were closed as `not_planned` in one sitting.
        Handing the whole ticket over is what lets `Ticket.delivered` govern both surfaces instead
        of one.

        AN EMPTY BOARD IS READ ONCE TOO (#490). `_role()` asks twice — the corpus note's removed
        requirements (`corpus_findings`) and the cards it hands the role — and an empty list is
        falsy, so a board with no cards was read again by the second ask.
        """
        if self._board_loaded():
            return list(self._board_tickets)
        tickets, error = self._read_board()
        if error:
            log.info("[%s] the role answers without the board (%s)",
                     getattr(self.project, "name", "?"), error)
            return None
        self._board_tickets = tickets
        self._board_read_empty = not tickets
        return list(tickets)

    def _board_loaded(self) -> bool:
        """Whether this module already holds the board: cards, or a read that found none."""
        return bool(self._board_tickets) or getattr(self, "_board_read_empty", False)

    def _workspace(self):
        """What the role can READ during a conversation: the documentation repo AND the code.

        THE PROMPT PROMISED THE CODE AND THE RUNTIME DID NOT DELIVER IT. `product.md` says "You
        also have read access to the source code, and you should use it: a claim about what the
        product does today is worth far more when you have opened the file than when you have
        inferred it from a document" — and every conversational operation handed over the docs
        checkout alone. Asked to write the requirements of an existing product, the role answered
        that it could not: "não tenho o código do produto acessível, só a pasta de requisitos. Sem
        ele, qualquer coisa que eu escreva sobre o comportamento actual é adivinhação." Refusing to
        guess is the behaviour we want — against a promise the system itself had broken.

        Both are mounted under one directory because the agent runs with `cwd` at the workspace
        root, and everything it may open should live inside it. Writing still goes through
        `propose_requirement`'s own clone — nothing here is ever committed.

        REAL CONTENT, NOT TWO POINTERS OUT OF THE TREE (board #1). This used to be a root holding
        two symlinks to checkouts elsewhere, chosen because two copies are hundreds of megabytes
        and this runs on every message. The cost argument was right and the conclusion was not:
        `product/workspace.py` had already solved exactly this with git worktrees — real files whose
        objects are shared, so it costs a file write rather than a clone — and said, in its own
        docstring, why the symlink shape must be avoided: *"a confined sandbox will not follow a
        link that leaves its root, so a symlinked layout would reproduce exactly the failure this
        exists to avoid."*

        That is not hypothetical and it is not cosmetic: it is the AGNOSTICISM claim. Codex's
        `-s read-only` is a sandbox policy that confines the process; Claude's tool allowlist is
        not. The same layout therefore reads everything on one engine and NOTHING on another, with
        answers still arriving either way — and "vendor-agnostic" is one of the three sentences this
        product is sold on. `compose()` existed, was tested, and was called by nothing: the
        fifteenth time in this codebase that the right mechanism was built and then not reached.

        Degrades honestly: if the source cannot be fetched, the docs checkout is returned alone and
        `_mounted()` reports it, so the prompt stops claiming access that does not exist.

        A VIEW PER TURN (#266 slice 2, ADR-0051 D11). The composed root below is the CACHE, rebuilt
        in place; what the agent reads is a view of this module's own, made from it
        (`workspace.turn_view`) and removed by `release()` when the turn ends. With conversations
        in parallel, one turn recomposing the shared root reset what another turn's agent was
        reading — so no two turns share one, and the degraded shapes get their own copy too.

        EVERY SOURCE OF THE PRODUCT, NOT THE PROJECT'S ONE (#268, ADR-0052 D14, D16). This mounted
        `forge.repo` alone, so in a product of several repositories the role could read the other
        services' concepts and not open their code. Now every repository `sources:` declares is
        brought up — sparse, partial, side by side (`product/sources.py`) — and placed under
        `src/`; one that could not be is kept with why, for the prompt to name. A product of one
        source is the same shape with one source, on this same path."""

        from beeverforge.adapters.sandbox.base import Workspace
        from beeverforge.adapters.sandbox.registry import judging_worktree
        from beeverforge.product.sources import NOT_CHECKED_OUT
        from beeverforge.product.workspace import compose, hold_views

        docs = self.context().docs_path
        branch = getattr(getattr(self.project, "product", None), "docs_branch", "main")
        if hasattr(self, "_combined"):
            return (judging_worktree(self.project, root=self._combined),
                    Workspace(path=self._combined, branch=branch, base_branch=branch))

        # where the turn views of this project live: beside the cache they are made from
        turns = os.path.join(os.path.dirname(str(docs)), f"{self.project.name}-turns")
        checkouts = self._source_checkouts(docs)
        self._own_source, self._left_out = checkouts.own, checkouts.left_out
        self._mounted_sources, self._missing_sources = {}, dict(checkouts.missing)
        if not checkouts.placed:
            self._combined, self._mounted_code = self._own_view(turns, docs=docs), None
            self._docs_at = "."
            _log_mount(self.project, self._combined, docs=self._combined, code=None,
                       missing=self._missing_sources)
            return (judging_worktree(self.project, root=self._combined),
                    Workspace(path=self._combined, branch=branch, base_branch=branch))

        # A STABLE path, rebuilt in place — not a temp directory per message. The module is
        # constructed fresh for every message (deliberately: one conversation must not carry
        # another's state), so `mkdtemp` here meant one directory nobody ever removed, per message.
        # `compose` is idempotent at a fixed root, so the ordinary turn — the cache has not moved —
        # costs a `rev-parse` and no checkout at all.
        # Beside the checkouts it is built from, derived from the cache's own location, so it
        # follows the cache wherever it lives instead of assuming a path a deploy can move.
        root = os.path.join(os.path.dirname(str(docs)), f"{self.project.name}-view")
        try:
            # ONE COMPOSE AT A TIME PER ROOT, and the turn's view is taken under the same lock: a
            # view linked while another turn's compose was replacing a worktree would hold half of
            # each. The lock covers a `rev-parse` and a link per file — never a model call, and
            # never a fetch: every source was brought up before it.
            with _view_lock(root):
                # THE TURN HOLDS THE CHECKOUTS ITS VIEWS STAND ON (#92), from the moment each is
                # placed (#454) to `release()`, under a marker of its own (`_hold_token`)
                held = self._held_views = [*getattr(self, "_held_views", ())]
                ws = compose(
                    docs_checkout=docs, sources=checkouts.placed, root=root,
                    hold=lambda view: held.extend(hold_views([view], holder=self._hold_token())))
                mine = self._own_view(turns, docs=ws.docs, sources=dict(ws.sources),
                                      shared=str(ws.path))
        except Exception as exc:  # noqa: BLE001 — a workspace problem degrades, never raises
            # Documentation-only rather than nothing: a question about requirements is still
            # answerable, and `mounted()` will tell the prompt the code is not there.
            log.warning("product: could not compose the workspace for %s (%s) — answering from "
                        "the documentation alone", getattr(self.project, "name", "?"), exc)
            self._combined, self._mounted_code = self._own_view(turns, docs=docs), None
            self._docs_at = "."
            self._missing_sources.update({r: NOT_CHECKED_OUT for r in checkouts.placed})
            _log_mount(self.project, self._combined, docs=self._combined, code=None,
                       missing=self._missing_sources)
            return (judging_worktree(self.project, root=self._combined),
                    Workspace(path=self._combined, branch=branch, base_branch=branch))
        for repo in checkouts.placed:
            if repo not in ws.sources:
                # THE HONEST HALF of the same degrade: `compose` records why in `missing` rather
                # than dropping the repo silently, and that reason is worth a log line — a role told
                # it has no code when the checkout was fine is the exact confusion this board item
                # is about. The prompt gets the plain sentence; git's words stay in the log.
                log.warning("product: the source %s of %s was not placed in the workspace (%s) — "
                            "the role will be told it cannot open it", repo,
                            getattr(self.project, "name", "?"),
                            ws.missing.get(repo, "no reason given"))
                self._missing_sources[repo] = NOT_CHECKED_OUT
        self._combined, self._docs_at = mine, "docs"
        own = getattr(self, "_turn_view", None) == mine
        self._mounted_sources = {repo: (os.path.join(mine, "src", placed.name) if own
                                        else str(placed))
                                 for repo, placed in ws.sources.items()}
        self._mounted_code = self._mounted_sources.get(checkouts.own)
        _log_mount(self.project, self._combined, docs=os.path.join(mine, "docs"),
                   code=self._mounted_code, mounted=tuple(self._mounted_sources),
                   missing=self._missing_sources)
        return (judging_worktree(self.project, root=self._combined),
                Workspace(path=self._combined, branch=branch, base_branch=branch))

    def _source_checkouts(self, docs):
        """Every source the product declares in the documentation checkout at `docs`, brought up
        for this turn side by side — and nothing it does not declare (#268)."""
        from beeverforge.product.sources import check_out, declared

        found = declared(docs)
        if found.sources:
            # resolved once, here, rather than raced for by one thread per source
            _ = self.token
        return check_out(self._source_repo(), found,
                         lambda repo, spelling, own: self._source_checkout(repo, spelling,
                                                                           own=own))

    def _own_view(self, turns: str, *, docs, sources=None, shared: str | None = None) -> str:
        """This module's own view, made under `turns` — or, when one cannot be made, an EMPTY view
        of its own, said out loud.

        NEVER THE SHARED DIRECTORY (#1460). It fell back to the directory the view would have been
        made from, "answering from something rather than nothing" — and that directory holds every
        description of the code the context repository publishes, the ones that no longer match
        the code included, which may not be removed from it because other turns read it too. A
        reader is never handed a description that does not match the code, so a view that could
        not be made is an empty one, as it already was when something is withheld: an answer from
        the prompt alone, said in the log. `shared` is still named there, for whoever reads it.

        MADE TO THE TURN'S AUDIENCE (#269 slice 3, ADR-0053 D10). The role reads this directory
        with its harness's tools, so it is a path into the prompt like the pack and the searches:
        a document this turn may not be shown, and a private conversation's distillate that is not
        this one's, are never copied into it (`_withheld_from_view`). And WHEN SOMETHING IS
        WITHHELD THERE IS NO SHARED FALLBACK: the shared directory holds every document, so a view
        that could not be made is an empty one — an answer from the prompt alone, said in the log —
        never the whole repository."""
        from beeverforge.product.workspace import turn_view

        withheld = self._withheld_from_view(docs)
        if withheld is None:
            return self._an_empty_view(turns, "its documents could not be judged", 0)
        try:
            made = turn_view(turns, docs=docs, sources=sources, withheld=withheld,
                             copies=self._may_be_written_in())
        except Exception as exc:  # noqa: BLE001 — a view problem degrades, never raises
            fallback = shared if shared is not None else str(docs)
            log.warning("the view of %s could not be made from %s (%s)",
                        getattr(self.project, "name", "?"), fallback, exc)
            if not fallback or not os.path.isdir(fallback):
                # NOTHING THERE TO READ, so nothing to keep from the turn: the harness cannot stand
                # in it and the answer fails, said — as it did before there was an empty view
                return fallback
            return self._an_empty_view(turns, "the view could not be made", len(withheld))
        self._turn_view = str(made)
        return str(made)

    def _may_be_written_in(self) -> bool:
        """Whether a harness that reads this module's views is kept from writing by its
        instructions alone, so that a view must hold copies and not links (#168)."""
        from beeverforge.adapters.agent.base import PLANNERS_READ_ONLY_BY_INSTRUCTION
        from beeverforge.adapters.agent.registry import harness_kind

        return any(harness_kind(self.project, role) in PLANNERS_READ_ONLY_BY_INSTRUCTION
                   for role in ("product", "techlead"))

    def _withheld_from_view(self, docs) -> list[str] | None:
        """The documentation's files this turn's view may not hold — its audience's reading
        (`documents/record.py::withheld`): the client's unless `answer` was told the turn answers
        one of the product's own people in private, and the conversation it answers in, for the
        distillates. The curated truth — the requirements and the glossary, which every prompt
        carries — is every reader's.

        None when the repository could not be walked: nothing is decided about a file that was
        never looked at, so the view is made empty (`_own_view`)."""
        from beeverforge.product.documents.record import withheld
        from beeverforge.product.index.sync import is_requirement_file
        from beeverforge.product.loader import DOMAIN_DIRNAME

        # EVERY DOCUMENT, whoever the turn answers (the product owner's decision of 2026-09-25)
        audience = str(getattr(self, "_documents_audience", "") or INTERNAL)
        conversation = str(getattr(self, "_conversation", "") or "")
        try:
            requirements_dir = self.context().requirements_dir
        except Exception as exc:  # noqa: BLE001 — the default folder, the corpus's own default
            log.info("the requirements folder of %s could not be read (%s) — the view keeps "
                     "`requirements/` as the curated truth", getattr(self.project, "name", "?"),
                     exc)
            requirements_dir = "requirements"

        def curated(path: str) -> bool:
            return (is_requirement_file(path, requirements_dir)
                    or path.startswith(f"{DOMAIN_DIRNAME}/"))

        try:
            held = withheld(Path(docs), audience, own=conversation, curated=curated)
        except Exception as exc:  # noqa: BLE001 — what could not be judged is not handed over
            log.error("BEEVERFORGE_PRODUCT_VIEW_UNJUDGED project=%s (%s) — the documents of this "
                      "turn's view could not be judged, so none are handed over",
                      getattr(self.project, "name", "?"), exc)
            self._view_withheld = -1
            return None
        self._view_withheld = len(held)
        if held:
            log.info("BEEVERFORGE_PRODUCT_VIEW_WITHHELD project=%s audience=%s withheld=%d — "
                     "documents this turn may not be shown are not in its view",
                     getattr(self.project, "name", "?"), audience, len(held))
        return held

    def _an_empty_view(self, turns: str, why: str, withheld: int) -> str:
        """The degrade of a view that could not be made: an empty view of the turn's own, removed
        with the turn — never the shared one, which holds every document and every description of
        the code, the ones that no longer match it included.
        When not even that can be made, a path that holds nothing: the harness then cannot stand
        in it and the answer fails, which is a failure said out loud and never a disclosure."""
        from beeverforge.product.workspace import empty_turn_view

        log.error("BEEVERFORGE_PRODUCT_EMPTY_VIEW project=%s — could not make this turn a view "
                  "of its own (%s; %d document(s) may not be shown to it), so it reads none "
                  "rather than the shared directory", getattr(self.project, "name", "?"), why,
                  withheld)
        try:
            made = empty_turn_view(turns)
        except OSError as exc:
            log.error("BEEVERFORGE_PRODUCT_NO_VIEW project=%s (%s) — not even an empty view could "
                      "be made", getattr(self.project, "name", "?"), exc)
            return os.path.join(turns, "no-view")
        self._turn_view = str(made)
        return str(made)

    def _hold_token(self) -> str:
        """The name of this module's own marker on the views it holds (#92): one per module, so two
        turns over the same views each hold, and let go of, only their own."""
        token = self.__dict__.get("_hold_name")
        if token is None:
            import uuid

            token = self.__dict__["_hold_name"] = uuid.uuid4().hex[:16]
        return token

    def release(self) -> None:
        """The view this module made for its turn, removed — and forgotten, so a later read makes
        a fresh one rather than reading a directory that is gone.

        ONLY WHAT `_workspace` MADE ITSELF. A view somebody handed this module (a test's fixture, a
        caller that set `_combined`) is not its to delete, and is left exactly as it was."""
        from beeverforge.product.workspace import release_turn_view, release_views

        # the end of the turn, whatever else is left: the hold never outlives it (#92)
        release_views(self.__dict__.pop("_held_views", ()), holder=self._hold_token())
        made = getattr(self, "_turn_view", None)
        if not made:
            return
        for attr in ("_turn_view", "_combined", "_mounted_code", "_facts_dir", "_docs_at",
                     "_mounted_sources", "_missing_sources", "_mount_list", "_own_source",
                     "_left_out", "_sight"):
            self.__dict__.pop(attr, None)
        release_turn_view(made)

    def _source_checkout(self, repo: str, spelling: str = "", *, own: bool = False):
        """One SOURCE of the product, brought up for a turn: a sparse, partial checkout cached
        between messages (`SparseRepoCache`, #268) — a `sources.Checkout` holding where it is, or
        why it is not. Never raises: it runs on a thread per source, and one source's trouble is a
        sentence in the prompt, never the turn.

        `own` is the registry project's own repository: addressed by the registry's spelling and
        read on the registry's declared base, else on the manifest's. Every other source is
        addressed as `sources:` spells it and read on its own default branch, since the registry
        declares no branch for it.

        A source brought up less than `BEEVERFORGE_SOURCES_FRESH_SECONDS` ago, for the same branch,
        is served as it was without asking its forge (#369): a commit pushed inside that window
        reaches the role on the first turn after it."""
        from beeverforge.product.sources import (
            NOT_ADDRESSABLE,
            NOT_CHECKED_OUT,
            Checkout,
            declared_elsewhere,
            fresh_for,
            no_declared_branch,
            why_not,
        )

        try:
            from beeverforge.loader import load_manifest_base_branch
            from beeverforge.runtime.repo_cache import SparseRepoCache

            try:
                url = self._clone_url((self._source_repo() if own else "") or spelling or repo)
            except Exception as exc:  # noqa: BLE001 — a forge this deployment cannot address
                log.warning("product: the forge of %s cannot address the source %s (%s)",
                            getattr(self.project, "name", "?"), repo, type(exc).__name__)
                return Checkout(why=NOT_ADDRESSABLE)
            cache = SparseRepoCache(fresh_for=fresh_for())
            # THE REGISTRY'S DECLARED BASE, OR THE REPOSITORY'S OWN (#162). `"main"` here was not a
            # harmless default: `git clone --branch main` against a `master` or `develop`
            # repository names nothing and fails, and this function's failure is silent by
            # contract — the role is told it cannot open the code and answers documentation-only
            # for ever. `""` lets the clone land where the repository points.
            path = cache.sync(self._source_key(repo), url,
                              load_manifest_base_branch(self.project, default="") if own else "")
            if path is None:
                return Checkout(why=why_not(cache.failure))
            declared = declared_elsewhere(self.project, path) if own else ""
            if declared:
                # its own cache key, so that neither checkout is moved back and forth each turn
                path = cache.sync(f"{self._source_key(repo)}--base", url, declared)
                if path is None:
                    log.warning("product: the base branch %s the manifest of %s declares could "
                                "not be checked out (%s)", declared,
                                getattr(self.project, "name", "?"), why_not(cache.failure))
                    return Checkout(why=no_declared_branch(declared))
            if not cache.partial:
                log.info("product: the source %s of %s was cloned WHOLE — its forge does not "
                         "serve partial clones", repo, getattr(self.project, "name", "?"))
            return Checkout(path=path, left_out=tuple(cache.left_out))
        except Exception as exc:  # noqa: BLE001 — no code is survivable; a silent promise is not
            log.warning("product: could not check out the source %s of %s (%s) — the role will be "
                        "told it cannot open it, instead of guessing about it", repo,
                        getattr(self.project, "name", "?"), type(exc).__name__)
            return Checkout(why=NOT_CHECKED_OUT)

    def _source_key(self, repo: str) -> str:
        """The cache key of one source: this project's, and the source's coordinate flattened — a
        name `RepoCache`'s other keys (`<project>-source`, `<project>--docs`) cannot take, whatever
        the source is called."""
        return f"{self.project.name}--source--{repo.strip('/').replace('/', '--')}"

    def mounts(self):
        """Every source the product declares, as this turn's view holds it — where each is, why each
        missing one is not, what the sparse checkout left out, and its module map CHECKED against
        the code mounted for it (#268, ADR-0052 D16, D18). None for a view somebody handed this
        module: nothing is known about its sources, and the prompt says only what `mounted` does.

        Once per module, which is once per turn: the map's check reads every file it was drawn
        from, and the role is built more than once inside one turn."""
        from beeverforge.product.sources import Mount, module_map

        self._workspace()
        if "_mount_list" in vars(self):
            return self._mount_list
        root = getattr(self, "_combined", None)
        where = getattr(self, "_mounted_sources", None)
        if not root or where is None:
            return None
        docs = _docs_root(self, default="docs")
        own = getattr(self, "_own_source", "")
        left = getattr(self, "_left_out", {}) or {}
        out = []
        for repo, path in where.items():
            mapped, why = module_map(docs, repo, Path(path))
            out.append(Mount(repo=repo, path=os.path.relpath(path, root),
                             own=repo.casefold() == own.casefold(),
                             left_out=tuple(left.get(repo, ())),
                             map=os.path.relpath(mapped, root) if mapped else "", map_why=why))
        out += [Mount(repo=repo, why=why, own=repo.casefold() == own.casefold())
                for repo, why in (getattr(self, "_missing_sources", {}) or {}).items()]
        out.sort(key=lambda m: not m.own)       # stable: the project's own first, then as declared
        self._mount_list = out
        return out

    def onboarding(self) -> list[tuple[str, str]]:
        """The onboarding's documents in this product's context repository, as `(path, what)`
        relative to the root the role stands in — only those on disk (#268, ADR-0052 D18)."""
        from beeverforge.onboarding.context import written_documents

        self._workspace()
        root = getattr(self, "_combined", None)
        docs = _docs_root(self, default="docs")
        if not root or docs is None:
            return []
        return [(os.path.relpath(docs / rel, root) + ("/" if rel.endswith("/") else ""), what)
                for rel, what in written_documents(docs)]

    def sight(self):
        """The turn's reading of the map (#268 slice 3, `product/sight.py`): every concept of every
        source's bundle checked against the code mounted for that source, the flows across them
        checked source by source, what is stale, what is blind, and the capabilities with every
        link that no longer holds. An empty one for a view somebody handed this module.

        Once per module, which is once per turn: the check reads every file a concept cites, and
        the role is built more than once inside one. One log line, with the counts."""
        from beeverforge.product import sight as seen

        self._workspace()
        if "_sight" in vars(self):
            return self._sight
        root = getattr(self, "_combined", None)
        # ONLY THE TURN'S OWN VIEW HAS WHAT DOES NOT MATCH REMOVED FROM IT (#1460): the shared
        # directory a degraded turn falls back to is read by other turns as well
        own = bool(root) and getattr(self, "_turn_view", None) == root
        try:
            made = seen.look(docs_root=_docs_root(self, default="docs"),
                             root=Path(root) if root else None, mounts=self.mounts(),
                             docs_rel=self.mounted().get("docs") or "docs", own=own)
        except Exception as exc:  # noqa: BLE001 — the sight is a reading, never the answer
            log.warning("[%s] the map could not be checked against the code this turn (%s)",
                        getattr(self.project, "name", "?"), exc, exc_info=True)
            made = seen.Sight()
        log.info("BEEVERFORGE_PRODUCT_SIGHT project=%s bundles=%d mounted=%d stale=%d blind=%d "
                 "left_out=%d dangling=%d withheld=%d", getattr(self.project, "name", "?"),
                 sum(1 for b in made.bundles.values() if b is not None), len(made.mounts),
                 len(made.stale), len(made.blind), made.left_out, len(made.dangling),
                 len(made.withheld))
        self._sight = made
        return made

    def mounted(self) -> dict[str, str]:
        """What is actually readable right now, for the prompt to describe REALITY.

        A fixed sentence claiming code access is exactly how the role came to tell a client it had
        verified something it could not open.

        DERIVED FROM THE PATHS THAT WERE BUILT, never from a constant. The names used to be two
        literals here and two symlinks over there, agreeing because somebody kept them in step —
        and what the prompt tells the role to open is the one string that must not be a guess. Now
        the workspace answers where it put things and this reports it relative to the root the
        agent stands in.
        """
        from beeverforge.knowledge.okf import OKF_DIRNAME, OKF_INDEX_FILE

        self._workspace()
        code = getattr(self, "_mounted_code", None)
        root = getattr(self, "_combined", None)
        facts = getattr(self, "_facts_dir", None)
        # WHERE THE DOCUMENTATION IS, AS THE VIEW WAS BUILT: under `docs/` whenever any source was
        # placed beside it — the project's own or another of the product's (#268) — and at the root
        # of a documentation-only view
        docs = _docs_root(self, default="docs" if code else ".")
        # WHETHER THIS PASS'S PACK HOLDS WHAT A KNOWLEDGE SOURCE FOUND, or said it could not
        knowledge = bool(getattr(self, "_knowledge_said", False))
        if not root or docs is None:
            return _with_facts({"docs": ".", "code": ""}, facts, root, knowledge=knowledge)
        out = {"docs": os.path.relpath(str(docs), root),
               "code": os.path.relpath(str(code), str(root)) if code else ""}
        # THE KNOWLEDGE BUNDLE, AND ONLY WHEN IT IS REALLY THERE — the rule `code` above already
        # follows, for a second reason that is specific to this key: the role composes its prompt
        # in THIS process, where every name in this dict is relative to a workspace root the
        # process is not standing in. A role that asked `Path("docs/.okf")` whether it exists
        # would be answered by the worker's own cwd — False on every project that has one, and
        # the section would be dead on all of them while looking wired. The existence question is
        # answerable here, where the absolute path is, and nowhere the prompt is built.
        door = docs / OKF_DIRNAME / OKF_INDEX_FILE
        if door.is_file():
            out["okf"] = os.path.relpath(str(door.parent), root)
        # THE SYSTEM LAYER (#268 slice 2), by the same rule: its door, only when it is on disk —
        # wherever the documentation is, a documentation-only view included.
        from beeverforge.knowledge.system.render import INDEX_FILE, SYSTEM_DIRNAME

        system = docs / OKF_DIRNAME / SYSTEM_DIRNAME / INDEX_FILE
        if system.is_file():
            out["system"] = os.path.relpath(str(system.parent), root)
        # THE FLOWS ACROSS SERVICES (#268 slice 3), by the same rule
        from beeverforge.knowledge.flows import FLOWS_DIRNAME

        flows = docs / OKF_DIRNAME / FLOWS_DIRNAME / OKF_INDEX_FILE
        if flows.is_file():
            out["flows"] = os.path.relpath(str(flows.parent), root)
        return _with_facts(out, facts, root, knowledge=knowledge)

    # ---- reading ----------------------------------------------------------------------------

    def hand_the_plan(self, block: str) -> None:
        """The plan the role laid out in the conversation this turn answers in, rendered
        (`plans.block`, #485) — told by the engine before the answer, and handed to the role
        `_role` builds, so "the next requirement" is the plan's next unwritten item."""
        self._plan_block = str(block or "")

    def holding_from(self, ts: str) -> None:
        """The `ts` of the oldest line of the conversation the prompt carries verbatim: the search
        before the turn leaves out what the prompt holds and finds what it does not."""
        self._held_from = str(ts or "")

    def answering_in(self, conversation: str) -> None:
        """The KEY of the conversation this module's turn answers in (#267 slice 3) — so the
        agenda the role reads is the one that conversation may see (`_loops_seen_in`). Told by
        the engine before the answer; a module is built per turn, so it holds one conversation's.
        Never told, it is nobody's: the room's items alone."""
        self._conversation = str(conversation or "")

    def answer(self, question: str, *, context: str = "", conversation: str = "",
               pending: str = "", intake: str = "", speaker=None,
               private: bool = False, now: str = "", attachments=(),
               elsewhere: str = "") -> ProductAnswer:
        """Anyone in the channel may ask. Returns an unavailable-with-reason answer rather than
        raising, because this is called straight from a chat listener.

        `speaker` is who asked, as a person of this product with their role in it
        (`product/speaker.py`, #266 slice 4) — handed to the role's prompt, so it knows who it is
        answering and in which role. None for a question nobody in a conversation asked (the
        factory's own, `engine.consult`).

        `private` is whether the conversation is the role and that person alone (`door.is_direct`)
        — with an engineer, the one place the briefing quotes the tech-lead's diagnosis as it
        wrote it (#267 slice 2, ADR-0052 D10). False, the room's reading, when a caller does not
        say.

        `now` is when the turn is (`product/clock.py::now_block`): today's date and how long ago
        the conversation's previous message was — "" from a caller that does not say.

        `attachments` are the files the message carries (#336): read into the facts pack before
        the role is asked (`_the_attachments`), and listed for it beside the question.

        `elsewhere` is what was said about the same thing in OTHER conversations of the product
        (`engine._with_elsewhere`), kept apart from `conversation` since lot 6: the conversation
        grows only at its end between two turns and is placed where a prompt cache keeps it, and
        this changes with the question."""
        ctx = self.context()
        if not ctx.available:
            return ProductAnswer(ok=False, error=ctx.reason)
        # THE DOCUMENTS THEY MAY BE SHOWN, by who asks and where (#269): an internal one only to an
        # engineer or a product admin in private — a name is content. DECIDED BEFORE THE VIEW IS
        # MADE (#269 slice 3): the view is a path into the prompt too, and it is made to this
        # audience (`_own_view`); a view an earlier stage of the turn made is the client's reading
        from beeverforge.product.documents.record import turn_audience

        self._documents_audience = turn_audience(speaker, private=private)
        sandbox, ws = self._workspace()
        # THE PRODUCT AS THE PANEL SHOWS IT, for a question somebody asked (#267): the pack this
        # answer's role reads carries the read model, and names only the person asking.
        self._facts_for = str(getattr(speaker, "id", "") or "")
        self._facts_via = str(getattr(speaker, "via", "") or "")
        # AND THE BRIEFING IN THEIR REGISTER: the raw diagnosis only to an engineer in private
        from beeverforge.product.briefing import raw_for

        self._raw_diagnosis = raw_for(speaker, private=private)
        # …AND A PARKED CARD IN THEIRS (#482): diagnosis, need or meaning
        from beeverforge.product.parked import register_of

        self._parked_register = register_of(speaker, private=private)
        # AND WHAT THE ENGINE SEARCHES THE PRODUCT'S MEMORY FOR BEFORE THE TURN (#269 slice 2): the
        # message, and the lines before it when it is too short to carry its subject
        # WHETHER OTHERS MAY READ THE REPLY goes with the speaker into their block, which gives a
        # card's pull request link only in private (`speaker._LINKS`)
        from beeverforge.product.speaker import Person

        if isinstance(speaker, Person):
            speaker = replace(speaker, private=bool(private))
        self._question = question
        self._said_before = conversation
        self._attachments = list(attachments or ())
        # the corpus note is NOT defaulted into `context` here any more: _role() carries it on
        # every prompt (the one seam), and doubling it up would say the same warning twice
        answer = self._role(pending=pending, **({"intake": intake} if intake else {})).answer(
            sandbox=sandbox, workspace=ws, question=question,
            context=context, conversation=conversation,
            **({"elsewhere": elsewhere} if elsewhere else {}),
            **({"speaker": speaker} if speaker is not None else {}),
            **({"now": now} if now else {}),
            **({"attached": self._attached_listed}
               if getattr(self, "_attached_listed", None) else {}),
            asked=self.already_asked(question))
        answer = _bound_answer(self, answer)
        _signal_gaps(self, answer)
        # WHAT THE PERSON READS cites each file as its repository reads it (#672) — after the gap
        # signal, which maps the reply's evidence back through the view it was read in
        return answer.model_copy(update=_in_repository_terms(self, {
            "text": answer.text, "ticket_title": answer.ticket_title,
            "decisions": answer.decisions, "gesture_args": answer.gesture_args},
            product_wide=True)) if hasattr(answer, "model_copy") else answer

    def _okf_dir(self) -> Path | None:
        """The bundle this role's reading is BOUND against, as an absolute path — the one folder
        per source repository (D-2, `.okf/repos/<owner--name>/`) when the context repository holds
        it; the root only when a bundle actually sits there; None when neither does.

        THE ROOT DOOR IS A LIST, NOT A BUNDLE. `_front_door` writes `.okf/index.md` at the root to
        link the per-source folders, and since D-2 no concept lives beside it — so a bound that
        read the root found `concepts/` empty and graded every citation `baixa`, on every project,
        while the prompt told the role to open that same door and follow its links. The third
        reading (#59) could therefore never reach `alta` against a bundle the platform itself had
        published. Found by review, 2026-09-06, while designing the plan that would have trusted
        that grade. `mounted()` keeps pointing the ROLE at the front door — it reads and follows
        links; the bound reads files, and needs the folder they are in."""
        from beeverforge.knowledge.okf import OKF_DIRNAME, OKF_INDEX_FILE
        root = getattr(self, "_combined", None)
        if not root:
            return None
        docs = _docs_root(self, default="docs")
        try:
            from beeverforge.adapters.forge.registry import repo_of
            from beeverforge.knowledge.pipeline import okf_subpath

            source = docs / okf_subpath(repo_of(self.project))
        except Exception:  # noqa: BLE001 — a project shape with no repo has no per-source folder
            log.debug("no per-source bundle path for this project", exc_info=True)
            source = None
        if source is not None and (source / OKF_INDEX_FILE).is_file():
            return source
        door = docs / OKF_DIRNAME
        # a bundle written at the root — one written before D-2, or one a test planted — is read
        # as before; a bare front door with nothing beside it is reported as the door it is.
        # THOSE TWO ARE THE ONLY WAYS HERE (a question raised in the review of #71): the
        # project's own repository is always among the product's `sources` —
        # `config.resolve_product_link` step 4 refuses the link otherwise — so a backfill
        # since #76 has written the per-source folder above for it, however many sources the
        # product declares.
        return door if (door / OKF_INDEX_FILE).is_file() else None

    def _okf_dirs(self) -> list[Path]:
        """EVERY bundle this role's reading is bound against: the project's own, as `_okf_dir`
        finds it, and then the folder of every other source the product declares (#268, ADR-0052
        D20).

        ONE SOURCE'S BUNDLE BOUNDED A PRODUCT'S ANSWER. A reading that cited the payments service's
        concept, in a product whose registry project is the web front end, was graded "not in the
        bundle" — `baixa`, and the caveat said to the client — about a concept the platform itself
        had published one folder along. The declaration is read from the view's own copy of the
        context repository, so the bound reads exactly what the role could open."""
        from beeverforge.knowledge.okf import OKF_INDEX_FILE
        from beeverforge.product.sources import bundle_home, declared

        dirs: list[Path] = []
        own = self._okf_dir()
        if own is not None:
            dirs.append(own)
        docs = _docs_root(self, default="docs")
        if docs is None:
            return dirs
        for repo in declared(docs).repos:
            home = bundle_home(docs, repo)
            if home is not None and (home / OKF_INDEX_FILE).is_file() and home not in dirs:
                dirs.append(home)
        # AND THE FLOWS ACROSS THEM (#268 slice 3): a flow's concept is cited like any other, and
        # a bound that could not find it would grade the answer that spans services the lowest
        from beeverforge.knowledge.flows import FLOWS_DIRNAME
        from beeverforge.knowledge.okf import OKF_DIRNAME

        flows = docs / OKF_DIRNAME / FLOWS_DIRNAME
        if (flows / OKF_INDEX_FILE).is_file():
            dirs.append(flows)
        return dirs

    def already_asked(self, text: str) -> str:
        """Was this asked before — by whom, and where it lives — as a prompt section, or "".

        FROM THE BOARD, THE CORPUS AND THE OPEN DECISIONS, NEVER THE TRANSCRIPT (#33): a repeat
        must be caught across people and channels, and the transcript knows one conversation.
        The three reads are the ones this module already makes for the prompt; an unreadable
        ledger costs the decisions half and nothing else, because a lead the role could have had
        is cheaper to lose than the answer.

        AND THE WHOLE MEMORY (#269 slice 3, ADR-0053 D7): what the product's index finds for it —
        a card closed years ago, a dropped or superseded requirement, a document, a distilled
        conversation (`_done_before`) — outside the semaphore, in this turn's scope. ONCE PER TEXT
        PER MODULE: the answer and the draft of the same message read the same section."""
        from beeverforge.product import asked

        said = vars(self).get("_already_asked") or {}
        if text in said:
            return said[text]
        loops: list = []
        try:
            from beeverforge.memory import store as loop_store

            loops = loop_store.read(self.project.name)
        except Exception:  # noqa: BLE001 — a lead lost, never an answer
            log.warning("could not read the ledger to check what was already asked",
                        exc_info=True)
        matches = asked.already_asked(text, cards=self._board_cards(),
                                      corpus=self.context().corpus, loops=loops,
                                      found=_done_before(self, text))
        # NOBODY NAMED (ADR-0051 D9): the section informs the answer, and the model is never
        # handed the name of whoever asked before — it could repeat it to someone else
        section = asked.render(matches, name_people=False)
        self.__dict__.setdefault("_already_asked", {})[text] = section
        return section

    def settle_acceptance(self, text: str, *, conversation: str | None = None,
                          asked=None, read: str = "") -> tuple[str, object, bool] | None:
        """A reply that answers "did it work?" — closes the loop with the CLIENT's verdict.

        Returns `(verdict, loop)` when one was settled, else None (the message was not an answer,
        and belongs to the normal conversation). Never closes on silence and never on a guess:
        `how_it_went` returns "" for anything ambiguous, and this returns None for it.

        When several deliveries are awaiting an answer, a REF NAMED IN THE TEXT settles that one —
        never a guess. Failing that, the NEWEST is settled and the caller names it in the reply, so
        a wrong guess is at least visible and correctable.

        A RELEASE LOOP COMES BACK OPEN, whatever the verdict (#273): this reads what was said and
        cannot know who said it, and a release's verdict counts only from somebody who may act on
        it. The release gate closes it (`engine._maybe_release`).

        ONLY WHAT WAS ASKED WHERE THE REPLY IS WRITTEN (#267 slice 3): `conversation` is the
        conversation the reply was written in, and an acceptance asked in somebody's private
        conversation is not one it may answer (`_acceptances_here`). A caller that names none
        reads every acceptance, as before.

        WHAT WAS LAST ASKED THERE (K2, `product/last_asked.py`): `asked` is what the newest line of
        the role or the platform asked before the reply. When it was an acceptance, a bare verdict
        settles THAT one — the one just asked, not the newest — and when that one is not open any
        more it settles NOTHING (never another that happens to be open). When it was anything
        else, or nothing, a bare "sim" or "não" settles nothing (the role reads it), and so do a
        requirement's number on its own and a verdict word on its own ("funcionou"): only a message
        that names a delivery and says nothing but how it went settles one, that one. A caller that
        hands none reads as before.
        """
        from beeverforge.memory import store as loop_store
        from beeverforge.product.followup import (
            about_something_else,
            how_it_went,
            is_release,
        )

        try:
            ledger = loop_store.read(self.project.name)
        except Exception:  # noqa: BLE001 — an unreadable ledger must not eat the message
            log.warning("could not read the ledger to settle an acceptance", exc_info=True)
            return None
        open_acc = _acceptances_here(self.project, ledger, conversation)
        if not open_acc:
            return None
        # A NAMED RELEASE WINS OVER "NEWEST" (found verifying #24 item 2, 2026-08-04): the ambiguous
        # branch used to tell the client "diga o número" while nothing anywhere read one back — the
        # loop was already closed as the newest guess before the client could even answer. Resolved
        # here, BEFORE anything closes, so a correct reply never gets overruled by a guess.
        named = _named_release(text, open_acc) or _named_requirement(text, open_acc)
        from beeverforge.product import last_asked
        from beeverforge.product.addressing import without_the_roles_address
        from beeverforge.product.followup import says_only_how_it_went

        # "@po funcionou" answers the role; "@ana funcionou" is said to Ana
        said = without_the_roles_address(text, self.project)

        just_asked = None
        if asked is not None and getattr(asked, "kind", "") == last_asked.ACCEPTANCE:
            just_asked = max((x for x in open_acc if str(x.subject) == getattr(asked, "ref", "")),
                             key=lambda x: x.ts, default=None)
            if just_asked is None and named is None:
                # THE ONE ASKED LAST IS NOT OPEN ANY MORE (somebody else answered it, or the
                # release was closed by a click): a "sim" answers what was asked of THIS person,
                # and never another acceptance that happens to be open
                return None
        elif asked is not None and getattr(asked, "known", False):
            # NOBODY HAD JUST ASKED THIS PERSON WHETHER IT WORKED: the role asked something else
            # last, or nobody asked them anything here. A bare "sim" is the role's to read (K2), and
            # so is a verdict word alone: "a reunião funcionou bem, obrigado" closed the newest
            # delivery of the product. Only a message that NAMES a delivery and says nothing but how
            # it went settles one, and it settles that one
            named = named or _named_by_its_card(text, open_acc)
            if named is None or not says_only_how_it_went(said, named):
                return None
        loop = named or just_asked or max(open_acc, key=lambda x: x.ts)
        ambiguous = (named is None and just_asked is None
                     and len({_question_of(x) for x in open_acc}) > 1)
        # THE COPY ASKED HERE (#448 slice 4). A release asked of its requester in their own
        # conversation is also the room's question, and both are open where they answer: the
        # question is chosen above, and the copy it settles is the one asked where they wrote.
        here = str(conversation or "")
        loop = next((x for x in open_acc if _question_of(x) == _question_of(loop)
                     and here and str((x.context or {}).get("conversation") or "") == here), loop)

        # `read`: A VERDICT THE CALLER ALREADY READ IN `text` by this same reader or judge (a
        # session checks the person's words before it answers for them), not read a second time
        verdict = read if read in ("worked", "did-not-work") else ""
        if not verdict:
            # WHICH DELIVERY FIRST, THEN WHETHER THE MESSAGE IS ABOUT IT, AND ONLY THEN A VERDICT.
            # The verdict was read first, from any short message with an "ainda" in it: an order
            # about another requirement closed this delivery as not working
            other = about_something_else(text, loop)
            if other:
                log.info("BEEVERFORGE_PRODUCT_NOT_ABOUT_THE_DELIVERY project=%s delivery=%s — %s; "
                         "its question stays open", self.project.name, loop.subject, other)
                return None
            verdict = how_it_went(said, loop)
        if not verdict:
            # AMBIGUOUS IS NOT "NO ANSWER". "ok", "beleza", "conferi", "testei" all used to close a
            # delivery as accepted; they now reach here, and a model decides whether the person
            # actually said it works (ADR-0029) — of the delivery chosen above. No open acceptance
            # → no call, so this costs nothing on an ordinary message.
            verdict = (self._judge_acceptance(text, conversation=conversation, loop=loop)
                       if conversation is not None else self._judge_acceptance(text, loop=loop))
            if not verdict:
                return None

        # A RELEASE LOOP IS NEVER CLOSED HERE, and two defects taught it. The first was an
        # AMBIGUOUS "funcionou": the guess was recorded as `worked` first and the "which one?"
        # question went out second — so the client's later, correct answer found its loop already
        # closed, and the ledger said a release was accepted that nobody had confirmed. The second
        # was a REFUSED one (#273): a "funcionou" from somebody off the admin list closed the loop
        # as `worked` here, before the release gate asked who was speaking. The gate refused them
        # and released nothing, and the question an admin should still have been asked was gone,
        # with the ledger saying the release was accepted. Whether a release's verdict counts
        # depends on who gave it, which this method cannot see; the gate can, so the gate closes
        # the loop — on a "não funcionou", and on a "funcionou" once `may_act` has passed.
        #
        # An ordinary delivery keeps the close-newest-and-name-it behaviour: a wrong guess there
        # costs one visible correction, and nothing it closes spends anything.
        if is_release(loop):
            return verdict, loop, ambiguous
        _close_a_delivery_s_acceptance(self.project.name, ledger, loop, verdict)
        return verdict, loop, ambiguous

    def record_decisions(self, labels: list[str], *, channel: str = "", conversation: str = "",
                         person: str = "") -> int:
        """Open one loop per decision she just asked for. Returns how many were new.

        Deduplicated by label: re-asking the same thing in a later message must not stack a second
        reminder — the person would be chased twice about one decision and read it as a machine
        that is not listening.

        ASKED OF A PERSON, IN A CONVERSATION (#266 slice 4, ADR-0051 D11). The decisions are the
        ones she asked in her answer to `person`, in `conversation`, and the loop records both —
        as digests (`speaker.sealed`): the ledger is read into every conversation's prompt (the
        decisions register, "possibly already asked"), and what it needs is to compare, never to
        name. Only that person, there, closes it (`close_decisions_answered`). The same label
        asked of somebody else is their decision, with a loop of its own. A caller that names
        nobody opens loops the old way, which any message in their room closes."""
        if not labels:
            return 0
        from beeverforge.memory import store as loop_store
        from beeverforge.memory.ledger import DECISION, open_loop, waiting
        from beeverforge.product.followup import OWNER

        try:
            ledger = loop_store.read(self.project.name)
        except Exception:  # noqa: BLE001 — never lose the reply because the ledger is unreadable
            log.warning("could not read the ledger to record decisions", exc_info=True)
            return 0
        scope = _asked_of(person, conversation or channel)
        already = {x.subject for x in waiting(ledger, owner=OWNER)
                   if x.kind == DECISION and (not scope or _scope_of(x) == scope)}
        from datetime import UTC, datetime

        ts = datetime.now(UTC).isoformat()
        fresh = [open_loop(DECISION, _decision_key(lab), owner=OWNER, ts=ts, about=channel,
                           context={"asked": lab[:400], **scope})
                 for lab in labels if _decision_key(lab) not in already]
        if fresh:
            loop_store.write(self.project.name, fresh)
        return len(fresh)

    def close_decisions_answered(self, *, channel: str = "", conversation: str = "",
                                 person: str = "", only: str = "") -> int:
        """A person replied in this conversation — that IS the answer to what she asked them.

        The observation here is the human speaking, which is the same standard `acceptance_verdict`
        uses (ADR-0021: closed by observation, never self-report). Partial answers are safe: she
        has the conversation in memory now, so if something is still undecided her next reply
        re-asks it and a new loop opens. The alternative — keeping them open — chases a person
        about things they just discussed, which is how a channel gets muted.

        ONLY WHAT WAS ASKED OF THIS PERSON, HERE (#266 slice 4, ADR-0051 D11). This closed every
        open decision of the project on any message from anyone, so a decision asked of one person
        in one conversation was closed as `answered` by somebody else's "bom dia" in another, and
        nobody was ever chased about it: the observation has to be the right person's. `person`
        speaking in `conversation` (or at `channel`, the room it lives in) closes the loops opened
        for them there. A loop opened before this, which records nobody, closes as it always did
        — on a message in its own room. A caller that names nobody closes the old way, too.

        `only` is the one question the reply answers, by its subject, for a caller that knows which
        (a session's tool, ADR-0061): the others stay open.
        """
        from beeverforge.memory import store as loop_store
        from beeverforge.memory.ledger import DECISION, REPLIED, close_by_observation, waiting
        from beeverforge.product.followup import OWNER

        try:
            ledger = loop_store.read(self.project.name)
        except Exception:  # noqa: BLE001
            log.warning("could not read the ledger to close decisions", exc_info=True)
            return 0
        live = [x for x in waiting(ledger, owner=OWNER) if x.kind == DECISION]
        if person or conversation:
            live = [x for x in live if _answered_by(x, person=person,
                                                    where=(conversation, channel),
                                                    room=channel)]
        if only:
            live = [x for x in live if str(x.subject) == only]
        if not live:
            return 0
        # ONLY THESE LOOPS ARE HANDED TO THE CLOSE, never the ledger whole: two people asked the
        # same decision in one room hold loops that share `(kind, subject, about)`, and a close
        # keyed by that triple over the whole ledger would answer both
        rows = close_by_observation(
            live, {(DECISION, x.subject, x.about): REPLIED for x in live})
        if rows:
            loop_store.write(self.project.name, rows)
        return len(rows)

    def close_decisions_written(self, *, place: str, text: str, channel: str = "",
                                person: str = "") -> int:
        """An answer was WRITTEN DOWN (#687) — the one thing that makes a decision ANSWERED.

        `place` is where: a requirement's decision register, an accepted requirement, a fact. It
        answers the decisions asked of `person` (their digest; a loop that records nobody, of
        `channel`'s room) that `text` is about — the question and the written words share at least
        what `asked.already_asked` calls a lead — and that are still open or were only REPLIED to.
        A written answer to something else answers nothing: marking it would be the defect again.
        Appended as a newer row of the same loop, never an edit of the old one."""
        from dataclasses import replace

        from beeverforge.memory import store as loop_store
        from beeverforge.memory.ledger import (
            ANSWERED,
            ANSWERED_IN,
            CLOSED,
            DECISION,
            decision_ended,
        )
        from beeverforge.memory.ledger import fold as fold_loops
        from beeverforge.product.asked import _plausible, overlap, tokens
        from beeverforge.product.followup import OWNER
        from beeverforge.product.speaker import sealed

        place = " ".join(str(place or "").split())[:200]
        if not place:
            return 0
        try:
            ledger = loop_store.read(self.project.name)
        except Exception:  # bookkeeping: a ledger that cannot be read answers nothing
            log.warning("could not read the ledger to record a written answer", exc_info=True)
            return 0
        written = tokens(text)
        rows = []
        for loop in fold_loops(ledger):
            if loop.kind != DECISION or loop.owner != OWNER or decision_ended(loop) == ANSWERED:
                continue
            scope = _scope_of(loop)
            theirs = scope["asked_of"] == sealed(person) if scope else loop.about == channel
            if not theirs:
                continue
            asked = str((loop.context or {}).get("asked", "") or "")
            if not _plausible(*overlap(tokens(asked), written)):
                continue
            rows.append(replace(loop, state=CLOSED, outcome=ANSWERED,
                                context={**(loop.context or {}), ANSWERED_IN: place}))
        if rows:
            loop_store.write(self.project.name, rows)
        return len(rows)

    def next_requirement_number(self) -> int:
        """The floor the next requirement is minted from: one past every number ever used (#490).

        The corpus holds only the files the context repository has now, so a removed requirement's
        number was minted again. Here every source that still remembers one retires it
        (`product.retired`): the cards on the board citing it, open or closed; the ledger's loops;
        and the context repository's history. A source that cannot be read is logged and skipped —
        the others still count — and this never raises: the mint under the semaphore can only
        raise the floor it is handed (`propose_requirement`)."""
        from beeverforge.memory import store as loop_store
        from beeverforge.product import retired

        ctx = self.context()
        cards = self._board_cards()
        if cards is None:
            log.warning("[%s] the board was not read, so the numbers its cards cite are not "
                        "retired for this mint", getattr(self.project, "name", "?"))
        cited = {n for n in (_cited_requirement(getattr(t, "body", "") or "")
                             for t in cards or []) if n is not None}
        history = retired.numbers_in_history(ctx.docs_path, ctx.requirements_dir)
        return next_number(ctx.corpus, retired=retired.retired(
            # an unreadable ledger reads as none, and says so where it is read (`store.read`)
            cited, retired.numbers_in_ledger(loop_store.read(self.project.name)), history))

    def corpus_findings(self) -> list:
        """The corpus's own findings, and a requirement removed while delivered cards cite it
        (#490, `corpus.removed_requirements`): the removal happens in the context repository, so
        it is said here, naming the cards. The cards are the board's, read once per module
        (`_board_cards`); an unreadable board adds nothing, and says so."""
        from beeverforge.product.corpus import removed_requirements

        ctx = self.context()
        cards = self._board_cards()
        if cards is None:
            log.info("[%s] the board was not read, so no removed requirement is reported",
                     getattr(self.project, "name", "?"))
        cited: dict[tuple[int, str], list[str]] = {}
        for card in cards or []:
            filed = _cited_identity(getattr(card, "body", "") or "")
            if filed is not None and filed.path and getattr(card, "delivered", False):
                cited.setdefault((filed.number, filed.path), []).append(
                    ref_label(str(card.number)))
        return [*_with_their_cards(ctx.corpus, cards or []),
                *removed_requirements(ctx.corpus, cited)]

    def _corpus_note(self) -> str:
        """Problems with the corpus travel WITH every operation (via `_role()`'s wrapper — the one
        seam every prompt passes through). A role reasoning over a corpus with dangling references
        or two live versions of one promise should say so rather than draft, judge or queue
        confidently from a broken map."""
        errors = _errors_in(self.corpus_findings())
        if not errors:
            return ""
        listed = "; ".join(f"{f.path}: {f.message}" for f in errors[:5])
        return (f"NOTE — the requirements corpus has {len(errors)} unresolved problem(s), so parts "
                f"of it may be untrustworthy: {listed}")

    # ---- writing ----------------------------------------------------------------------------

    def _judge_acceptance(self, text: str, *, conversation: str | None = None, loop=None) -> str:
        """`worked` | `did-not-work` | "" for a reply the lexical gate could not classify — of the
        delivery `loop`, the one the caller settles; with none given, the newest asked here.

        THE JUDGE IS ASKED ABOUT THE DELIVERY ITS VERDICT SETTLES. It was told of the newest one
        open while the verdict closed the one asked last. "Neither", and "about something else",
        are no verdict.

        Reads the ledger FIRST: with nothing awaiting acceptance there is nothing to judge, so an
        ordinary message never pays for a model call — and with nothing awaiting it HERE
        (`_acceptances_here`), neither does a message in another conversation."""
        from beeverforge.memory import store as loop_store
        from beeverforge.product.followup import reads_as_a_reply

        # A QUESTION, OR A PARAGRAPH, IS NOT AN ANSWER TO "DID IT WORK?": no ledger read, no model
        if not reads_as_a_reply(text):
            return ""
        try:
            open_acc = _acceptances_here(self.project, loop_store.read(self.project.name),
                                         conversation)
        except Exception:  # noqa: BLE001
            log.warning("could not read the ledger to judge an acceptance", exc_info=True)
            return ""
        if not open_acc:
            return ""
        loop = loop or max(open_acc, key=lambda x: x.ts)
        ctx = self.context()
        if not ctx.available:
            return ""
        try:
            sandbox, ws = self._workspace()
            verdict = self._role().judge_acceptance(
                sandbox=sandbox, workspace=ws, reply=text,
                delivered=_delivered_as(loop, ctx.corpus))
        except Exception:  # noqa: BLE001
            log.warning("could not judge an acceptance", exc_info=True)
            return ""
        return verdict if verdict in ("worked", "did-not-work") else ""

    def confirmed(self, reply: str, *, proposal: str, told: str = "",
                  ordered: bool = False) -> str:
        """`approve` | `reject` | `neither` for a reply the lexical gate could not classify — or,
        `ordered`, for a message that may itself be the order (`judge_confirmation`).

        Degrades to `neither` on any trouble: a proposal that stays pending costs one message, and
        an approval invented by a failure costs a requirement nobody agreed to."""
        ctx = self.context()
        if not ctx.available:
            return "neither"
        try:
            sandbox, ws = self._workspace()
            return self._role().judge_confirmation(
                sandbox=sandbox, workspace=ws, reply=reply, proposal=proposal,
                **({"told": told, "ordered": ordered} if ordered else {}))
        except Exception:  # noqa: BLE001
            log.warning("could not judge a confirmation", exc_info=True)
            return "neither"

    def claims_what_was_not_written(self, reply: str, *, claim: str, record: str,
                                    wrote: str = "") -> str:
        """`true` | `false` | `neither`: whether `reply`, on a turn that wrote nothing (or only
        `wrote`), says of its `claim` only what `record` holds (`ProductRole.judge_claim`). "" on
        any trouble, which no caller takes for a verdict — a wrong correction contradicts the role
        in front of the person (ADR-0031)."""
        try:
            sandbox, ws = self._workspace()
            return self._role().judge_claim(sandbox=sandbox, workspace=ws, reply=reply,
                                            claim=claim, record=record,
                                            **({"wrote": wrote} if wrote else {}))
        except Exception:  # noqa: BLE001 — see above
            log.warning("could not judge a claim of a write", exc_info=True)
            return ""

    def waits_held(self, number: str) -> list[str] | None:
        """The cards `number` waits for AS THE TRACKER HOLDS IT NOW — None when it could not be
        read. What a confirmed decision is reported from (`confirm._confirm_waits`)."""
        from beeverforge.runtime.waits import waits_of

        try:
            card = self._tracker().get_ticket(f"#{canonical_ref(number)}")
        except Exception as exc:  # noqa: BLE001 — unread, said by the caller
            log.info("could not read #%s back after a decision (%s)", number, str(exc)[:160])
            return None
        return [canonical_ref(w) for w in waits_of(card)]

    def draft(self, request: str, *, asked_by: str = "", conversation: str = "", reply: str = "",
              replacing: str = "") -> ProductAnswer:
        """Drafting is READ-ONLY: it produces a proposal and the conflicts it found, and writes
        nothing. Anyone may ask for one — the gate is on recording it, not on thinking about it.

        Written FROM the conversation (#661): `conversation` as the role read it, its `reply`
        that proposed the draft, and the draft it replaces (`replacing`) — see
        `engine.offer_draft`."""
        ctx = self.context()
        if not ctx.available:
            return ProductAnswer(ok=False, error=ctx.reason)
        sandbox, ws = self._workspace()
        role = self._role()
        # THE DUPLICATE CHECK BEFORE ANYTHING IS STAGED READS THE WHOLE MEMORY (#269 slice 3,
        # ADR-0053 D7): what the draft's conflicts are checked against is what the answer was
        # shown — a request dropped years ago is a `duplicates` conflict the person reads before
        # the yes. Handed only to a role whose `draft` takes it, like every keyword grown here.
        section = self.already_asked(request) if _takes(role.draft, "asked") else ""
        drafted_from = {name: value for name, value in (("conversation", conversation),
                                                         ("reply", reply),
                                                         ("replacing", replacing))
                        if value and _takes(role.draft, name)}
        sent = _documents_sent_here(self) if _takes(role.draft, "documents") else []
        drafted = role.draft(sandbox=sandbox, workspace=ws, request=request, asked_by=asked_by,
                             **({"asked": section} if section else {}),
                             **({"documents": sent} if sent else {}), **drafted_from)
        # A REQUIREMENT BELONGS TO THE WHOLE PRODUCT: each path in it from its repository's root,
        # naming the repository where the product has several (#672)
        if getattr(drafted, "draft", None) is None:
            return drafted
        return drafted.model_copy(update={
            "draft": _in_repository_terms(self, drafted.draft, product_wide=True)})

    # ---- the semaphore on what becomes work ---------------------------------------------------

    def _checked_write(self, *, act: str, kind: str, text: str, seen: int | None, write,
                       saved=None, judge=None, against=None, found) -> WriteResult:
        """One write of the product's record, through the product's semaphore (ADR-0051 D7).

        THE ONE DOOR every writer below goes through, for the reason `_tell_the_factory` gives for
        itself: eight writers wiring the lock each would become seven, and the one nobody wires
        mints a duplicate number. `write` runs inside the semaphore — mint, commit, push, file —
        and never a model; `judge` runs outside it. `found(item)` is this writer's own answer when
        what it was asked to write was saved moments ago in another conversation; `seen` is the
        sequence the staged proposal's check saw (None: a caller that ran no check — its check is
        now).

        A semaphore that could not be had in time, and a sequence that kept moving past every
        round, are both said to the person in a sentence, and neither writes anything."""
        from beeverforge.product import semaphore
        from beeverforge.product.voice import semaphore_busy, too_much_at_once

        # `getattr`, like the writers that call this: a module built without a project (a test's
        # `__new__`) is a product of one — no name — and its write still goes through the lock
        project = getattr(self, "project", None)
        lang = getattr(project, "language", None)
        # WHAT BECAME OF EACH WRITE, in order, on this module — a module is one turn's — so the
        # confirmation that asked for it can tell a write the semaphore refused from one that
        # happened, and keep a refused yes staged (`confirm._refused_for_contention`)
        outcomes = self.__dict__.setdefault("_write_outcomes", [])
        try:
            checked = semaphore.check_and_write(project, seen=seen, kind=kind, text=text,
                                                write=write, saved=saved, judge=judge,
                                                against=against)
        except semaphore.Busy as exc:
            outcomes.append("refused")
            return _could_not(semaphore_busy(language=lang), act=act, cause=exc)
        if checked.found is not None:
            outcomes.append("found")
            log.info("BEEVERFORGE_PRODUCT_JUST_ASKED act=%s ref=%s — saved moments ago in another "
                     "conversation; nothing written, the person is linked to it", act,
                     checked.found.ref or "-")
            return found(checked.found)
        if checked.crowded:
            outcomes.append("refused")
            return _could_not(too_much_at_once(language=lang), act=act,
                              cause="the product's write sequence moved on every round")
        outcomes.append("written")
        # A WRITE OF THE RUNNING TURN'S (#1016), whatever the writer returned: one that answers
        # `ok=False` may have written part of it (a branch pushed, a number minted, and then no
        # pull request), so the line a stopped turn says never reads it as nothing
        from beeverforge.product import stop

        stop.wrote(_named(checked.result))
        return checked.result

    def _same_as(self, text: str, items: list):
        """Of what was SAVED after a proposal's check, the item that IS it — or None.

        CALLED OUTSIDE THE SEMAPHORE, ALWAYS (`semaphore.check_and_write`), because it may ask the
        model: a judgement held under the lock would hold every other write of the product for as
        long as the model takes. Only the items that share enough words to be the same request
        reach the model at all; none does, and nothing is asked.

        When the model cannot say, the closest is taken as the match: the person is then linked to
        a card or a requirement close to what they asked for, and told so — a visible correction
        away — rather than a second copy of it written unchecked (ADR-0051: nothing is written
        unchecked)."""
        from beeverforge.product import semaphore

        close = semaphore.closest(text, items)
        if not close:
            return None
        verdict = ""
        try:
            sandbox, ws = self._workspace()
            verdict = self._role().judge_same(sandbox=sandbox, workspace=ws, request=text,
                                              candidates=[i.text for i in close])
        except Exception:  # noqa: BLE001 — an unjudged match falls back to the words, said below
            log.warning("could not judge whether a request is the same as one just saved",
                        exc_info=True)
        if verdict == "none":
            return None
        if verdict.isdigit() and 1 <= int(verdict) <= len(close):
            return close[int(verdict) - 1]
        log.warning("BEEVERFORGE_PRODUCT_SAME_UNJUDGED ref=%s — the model gave no verdict; the "
                    "closest saved item is taken as the match rather than write a second copy",
                    close[0].ref or "-")
        return close[0]

    def propose(self, answer: ProductAnswer, *, actor: str, asked_by: str = "",
                date: str = "", source: str = "", seen: int | None = None,
                on_own_behalf: bool = False, as_read: dict | str | None = None,
                compare: bool = True, agreed: bool = False) -> WriteResult:
        """Record a drafted requirement as a pull request — the sign-off surface.

        `compare` False writes exactly what was read, whatever was saved since: a session's yes
        performs the entry its person read, and is never linked to the requirement another person's
        request took (a number is its own only once it is written).

        Takes the ProductAnswer from `draft` rather than re-deriving one, so what a human saw in
        the conversation is exactly what gets committed.

        MINTED, COMMITTED AND PUSHED UNDER THE PRODUCT'S SEMAPHORE (ADR-0051 D7). Two proposals at
        once used to mint one number — the second push was refused and landed on a `req/N-…`
        branch under the same N. `seen` is the sequence the staged draft's check saw: a
        requirement saved since, by another conversation, that is the same request is linked
        instead of written again.

        `on_own_behalf` IS A PERSON RECORDING THEIR OWN REQUEST, as `proposed` (ADR-0047 §1,
        amended for #1012). Recording promises nothing, so it needs no allowlist; ACCEPTING does,
        and `accept` still asks `may_act`. The executor sets it only for the requester's own yes
        on the draft they were shown (`confirm.not_theirs`), and never for a guest.

        THE NEW TEXT OF A REQUIREMENT SOMEBODY ELSE JUST WROTE is not written over theirs:
        one saved since the draft's own check is found by its number, whatever either is called.

        `as_read` IS WHAT THE PERSON READ THAT THEIR YES DOES (`new_text.what_a_yes_does`): one of
        their own requirements written anew, or which ones are replaced. The base is asked again
        under the semaphore, and one that answers otherwise is not written (`WriteResult.stale`).
        What a new text leaves behind is dealt with in the same act: every card of it that has not
        started is kept from starting (`new_text.hold`)."""
        from beeverforge.product import new_text
        from beeverforge.product.speaker import is_guest
        from beeverforge.product.voice import changed_since, not_as_read, record_said

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        own = bool(on_own_behalf and actor and not is_guest(actor))
        if not own and not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        if not answer.ok or answer.draft is None:
            # `answer.error` is the ROLE's diagnosis — "the codex harness's draft could not be read
            # (JSONDecodeError)" — and it used to be handed over as the client's sentence.
            return _could_not(record_said("undrafted", language=lang),
                              act="draft a requirement", cause=answer.error)

        cfg = self.project.product
        docs = ctx.link.docs_repo
        title = answer.draft.title
        replaced = {f"REQ-{n:04d}" for n in what_it_replaces(answer.draft)}
        if as_read and as_read["revises"]:
            started = new_text.started_since(self, as_read)
            if started is None:
                return replace(_could_not(
                    changed_since("board", number=as_read["revises"], language=lang),
                    act="write a requirement anew", cause="the board was not read"), stale=True)
            if started:
                return WriteResult(
                    ok=False, refusal=NOT_WAITING, stale=True, detail=not_as_read(
                        what=changed_since("started", cards=started, language=lang),
                        language=lang))
        try:
            result = self._checked_write(
                act="propose a requirement", kind="requirement", text=title, seen=seen,
                write=lambda: propose_requirement(
                    docs_repo=docs, clone_url=self._clone_url(docs), draft=answer.draft,
                    token=self.token or "",   # `gh` has no ambient login in the worker
                    # …and on a non-GitHub forge that token must not reach `gh` AT ALL: it is this
                    # project's Azure/GitLab credential, and `gh` would export it to github.com.
                    forge_kind=self._forge_kind(),
                    # the two READS that used to be `gh` and now work on every vendor: which
                    # proposal branches exist (the number is minted against them) and whether this
                    # one was ever proposed. Not optional — a missing forge means "could not
                    # read", and the writer refuses rather than minting against a board it never
                    # saw.
                    forge=self._forge(),
                    # a floor, not the mint: the writer mints from the base its own clone holds,
                    # under the semaphore (`propose_requirement`)
                    number=self.next_requirement_number(),
                    requirements_dir=ctx.requirements_dir, asked_by=asked_by, date=date,
                    source=source, base=cfg.docs_branch, language=recorded(self.project),
                    as_read=as_read,
                    may_agree=may_act(self.project, actor, via=self._via),
                    agreed=agreed and may_act(self.project, actor, via=self._via),
                    agreed_by=actor),
                # a number minted is a number saved, landed or not: the next writer must see it
                saved=lambda r: ((f"REQ-{r.number:04d}", r.url)
                                 if r.number and not r.existed else None),
                judge=_anew_first(replaced, self._same_as) if compare else None,
                against=None if compare else (),
                found=lambda item: _saved_meanwhile(item, anew=item.ref in replaced, language=lang))
        except Exception as exc:  # noqa: BLE001 — a chat listener must not see a traceback
            return _could_not(record_said("propose_failed", language=lang),
                              act="propose a requirement", cause=exc)
        if getattr(result, "stale", False):
            self._context = None
            now = new_text.what_a_yes_does(self, answer.draft, asked_by=asked_by)
            result.detail = not_as_read(
                what=new_text.what_changed(self, as_read, now, language=lang), language=lang)
            return result
        if result.revised and result.merged and not result.existed:
            self._context = None    # …the text as it is AFTER the write just made
            was, now = ctx.corpus.by_number(result.number), self.context().corpus.by_number(
                result.number)
            if new_text.is_new_text(getattr(was, "body", None), getattr(now, "body", ""),
                                    exact=True):
                result.held, result.unheld = new_text.hold(self, result.number)
        # A REQUIREMENT WITH OPEN QUESTIONS CANNOT BE ACCEPTED YET (flow v2 lot 5): its questions
        # are also a conversation with the person who can answer them (`action_sessions`)
        from beeverforge.product import action_sessions

        if result.revised and not answer.draft.questions:
            # THE QUESTIONS WERE THE OLD TEXT'S, and the new one asks none
            action_sessions.settle_requirement(self.project, result.number, how="revised",
                                               by=actor, language=lang)
        action_sessions.after_a_proposal(self.project, result, answer.draft,
                                         asked_by=asked_by or actor, language=lang)
        return result

    def what_a_yes_does(self, draft, *, asked_by: str):
        """What a yes to `draft`, a request of `asked_by`, does to the requirements and the cards
        that are there (`new_text.Does`): what the question says, and what that yes carries."""
        from beeverforge.product import new_text

        return new_text.what_a_yes_does(self, draft, asked_by=asked_by)

    def _as_it_stands(self, result: WriteResult, number: int, act: str) -> WriteResult:
        """`result`, with the whole text of requirement `number` as it stands, when it refused a yes
        because that text is not the one its person read."""
        from beeverforge.product.corpus import _section, decision_cells
        from beeverforge.product.voice import text_changed

        if not result.stale:
            return result
        self._context = None
        one = self.context().corpus.by_number(number)
        result.text = text_digest(one.body)
        result.detail = text_changed(
            "drop_agreed" if act == "drop" and one.is_promise else act, number=number,
            title=one.title or one.slug, why=_section(one.body, "Why"),
            decisions=[decision for _day, decision, _who in decision_cells(one.body)],
            must_be_true=must_be_true(one.body), language=getattr(self.project, "language", None),
            out_of_scope=[x.strip()[1:].strip() for x in _section(
                one.body, "Out of scope").splitlines()
                if x.strip().startswith("-") and not x.strip()[1:].strip().startswith("(")])
        return result

    # ---- filing work ---------------------------------------------------------------------------

    #: Where a filed issue lands. A CONSTANT, never a parameter: TO-DO is what the poller pulls, so
    #: a column the caller could choose would be a money gate one argument wide. The product role
    #: writes work down; a human decides when it starts (ADR-0019 §5).
    #:
    #: A KEY, NOT A NAME (#496). What stays closed here is the CHOICE OF KEY, which is the half the
    #: money gate turns on; the name is the board's (`board.base.stage_column`), because only the
    #: deployment knows what its board calls the backlog. This held the platform's own `Backlog`
    #: and handed it to every board, and a Jira project whose workflow says otherwise refused it.
    FILING_KEY = "backlog"

    def _requirement_path(self, requirement) -> str:
        """This module's binding of `authoring.requirement_file`: the ONE renderer of a
        requirement's location, given this project's requirements directory.

        A method rather than five inline joins, and a shared function rather than a method, for the
        same reason at two altitudes: the writers that print a citation — the acceptance, the
        abandonment, the issue filer, the alignment, the orphan repair and the defect card — must
        all get the same answer, and the one that did not was found by rendering a path nobody
        could open (see `requirement_file`)."""
        return requirement_file(requirement,
                                requirements_dir=self.context().requirements_dir)

    def acceptance_refused(self, number: int, *, actor: str) -> WriteResult | None:
        """What would refuse `actor`'s agreement to requirement `number`, or None: the question a
        conversation asks BEFORE it puts the agreement to the person (2026-12-13), answered by the
        very rule `accept` applies. An acceptance was staged for their yes and then refused.

        NOT FOUND, ALREADY AGREED, NOT READABLE are None: each is said by whoever asks, in its own
        words, before this one matters."""
        from beeverforge.product.corpus import ACCEPTED

        ctx = self.context()
        req = ctx.corpus.by_number(number) if ctx.available else None
        if req is None or req.status == ACCEPTED:
            return None
        return self._held_back(req, actor=actor, force=False)

    def _held_back(self, req, *, actor: str, force: bool) -> WriteResult | None:
        """The one rule: the second yes is the requester's, and a requirement whose questions are
        still open is not agreed to."""
        from beeverforge.product import action_sessions
        from beeverforge.product.authoring import QUESTIONS_OPEN
        from beeverforge.product.voice import questions_still_open

        lang = getattr(self.project, "language", None)
        refused = _not_the_requester(
            getattr(self.project, "product", None), actor=actor,
            requester=getattr(req, "asked_by", ""), language=lang, project=self.project)
        # ONLY OF SOMEBODY WHO MAY SAY YES: a person off the list asks, and an admin's yes answers
        if refused and may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, refusal=NOT_YOURS, detail=refused)
        # THE GATE GATES (ADR-0047, 2026-12-09). The needs-action conversation of a requirement says
        # it "cannot be accepted until this is settled"; while it is open and the document still
        # has an open question, this refuses — in the person's language, pointing at the
        # conversation. An admin may FORCE it, which `accept` records in the register.
        gate = None if force else action_sessions.gate_of(self.project, int(req.number), req.body)
        if gate is None:
            return None
        return WriteResult(ok=False, refusal=QUESTIONS_OPEN, thread=gate.thread,
                           detail=questions_still_open(number=int(req.number),
                                                       count=len(gate.questions), language=lang))

    def accept(self, number: int, *, actor: str, force: bool = False,
               as_read: str = "") -> WriteResult:
        """Turn a written requirement into a PROMISE the factory defends (ADR-0032).

        The step that did not exist. `accepted` was read in four places and written by nothing, so
        every requirement stayed `proposed` unless a person edited the markdown by hand — two
        developer operations per requirement, in a product sold as needing no developer.

        Gated like every other write: an authorised person, one confirmation. It is the single most
        consequential act on this surface, because after it the factory ARGUES FROM this statement.

        `actor` is the PERSON's id — exactly what `may_act` checks against the allowlist, exactly
        what every sibling write branch passes. It used to be decorated with one chat vendor's
        mention syntax where the record was written, and the one call site that pre-decorated it
        made every channel acceptance fail this method's own re-gate; since #266 slice 6 nothing
        decorates it at all — the file names the person as the platform knows them.

        `as_read` IS THE TEXT THEY AGREED TO (`authoring.text_digest`). With another one there by
        now nothing is agreed, and the refusal carries it whole (`WriteResult.stale`). "" when the
        yes named the requirement by its number alone.
        """
        from beeverforge.product.authoring import accept_requirement
        from beeverforge.product.voice import record_said, requirement_not_found

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        if not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        req = ctx.corpus.by_number(number)
        if req is None:
            return WriteResult(ok=False, detail=requirement_not_found(number=number,
                                                                      language=lang),
                               refusal=NOT_FOUND)
        if req.status == "accepted":
            # `nothing_to_build` HERE TOO: a second acceptance is the catalog's retry door — it
            # runs the breakdown again — so a reading of the code has to answer the same the
            # second time, or the second click files what the first one rightly did not (#182).
            return WriteResult(ok=True, existed=True, ref=req.path,
                               detail=record_said("already_agreed", language=lang),
                               nothing_to_build=req.came_from_the_code)
        cfg = getattr(self.project, "product", None)
        held = self._held_back(req, actor=actor, force=force)
        if held is not None:
            return held
        from beeverforge.product import action_sessions

        # WHAT A FORCED ACCEPTANCE GOES PAST, recorded in the register below
        gate = action_sessions.gate_of(self.project, number, req.body) if force else None
        try:
            # UNDER THE SEMAPHORE FOR ITS WRITE ALONE (ADR-0051 D7): an acceptance has nothing to
            # duplicate — the clone says "already" — but its push to the context repository
            # collides with every other one, and the second of two used to be told it failed
            result = self._corpus_changed(self._checked_write(
                act=f"accept requirement {number}", kind="acceptance", text=f"REQ-{number:04d}",
                seen=None, against=(), found=lambda item: WriteResult(ok=True, existed=True),
                write=lambda: accept_requirement(
                    docs_repo=ctx.link.docs_repo,
                    clone_url=self._clone_url(ctx.link.docs_repo),
                    path=self._requirement_path(req),
                    number=number,
                    # decorated HERE, for the record alone — the raw id was what authorised the act
                    accepted_by=actor, as_read=as_read,
                    base=getattr(cfg, "docs_branch", "main"), language=recorded(self.project)),
                saved=_saved_in_the_repository))
            result = self._as_it_stands(result, number, "agree")
            # WHAT WAS JUST AGREED TO IS ALREADY BUILT, and the act says so itself (#182). Decided
            # on the requirement's own data — the evidence a baseline pass wrote into the file —
            # never on which surface the yes came from: both doors into an acceptance read this
            # field and neither asks the role to break built behaviour into issues.
            if result.ok:
                result.nothing_to_build = req.came_from_the_code
            if result.ok and not result.existed and gate is not None:
                result = self._forced_with_questions_open(number, actor, gate, result)
            if result.ok:
                # WHAT THE REQUIREMENT WAS BLOCKED ON IS SETTLED (K4): its open needs-action
                # conversations leave the list, saying it was accepted
                action_sessions.settle_requirement(self.project, number, how="accepted",
                                                   by=actor, language=lang)
            return result
        except Exception as exc:  # noqa: BLE001 — a chat listener must not see a traceback
            return _could_not(record_said("accept_failed", number=number, language=lang),
                              act=f"accept requirement {number}", cause=exc)

    def _forced_with_questions_open(self, number: int, actor: str, gate,
                                    result: WriteResult) -> WriteResult:
        """An acceptance an admin forced past open questions: said in the decision register, and
        the gate conversation settled as "accepted with questions open". The acceptance stands
        whatever happens here — a register that could not be written is said in the log AND in the
        result's sentence, never dropped."""
        from beeverforge.product import action_sessions
        from beeverforge.product.voice import accepted_with_questions_open, forced_not_recorded

        noted = self.record_decision(
            number, decision=accepted_with_questions_open(
                count=len(gate.questions), language=recorded(self.project)),
            actor=actor, where="product_accept force")
        if not (noted.ok or noted.existed):
            log.error("BEEVERFORGE_PRODUCT_FORCED_ACCEPT_NOT_RECORDED project=%s req=%s (%s) — the "
                      "requirement is accepted with %d questions open and its register does not "
                      "say so", getattr(self.project, "name", "?"), number,
                      str(noted.detail)[:120], len(gate.questions))
            said = forced_not_recorded(language=getattr(self.project, "language", None))
            result.detail = f"{result.detail} {said}".strip()
        action_sessions.settle_forced(self.project, number, by=actor,
                                      language=getattr(self.project, "language", None))
        return result

    def drop(self, number: int, *, actor: str, reason: str = "",
             as_read: str = "", said_in: str = "", replaced: str = "") -> WriteResult:
        """Record that a requirement will NOT be done — the act with no replacement.

        The lifecycle could write, agree and replace, and every one of those needs somebody to
        author a new text. It could not say "not this", which is the second most common thing that
        happens to a requirement in a real product conversation. Retiring by writing a replacement
        forces an invention to record an absence.

        Gated exactly like `accept`, and for a stronger reason on the accepted case: this is the
        only act that takes a promise BACK. `actor` is the RAW Slack id, decorated only where the
        human-readable record is written. `as_read` is the text they took back, as in `accept`.
        Whoever had asked for it is told, but for the conversation it is said in, `said_in`.
        """
        from beeverforge.product.authoring import drop_requirement
        from beeverforge.product.voice import record_said, requirement_not_found

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        if not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        req = ctx.corpus.by_number(number)
        if req is None:
            return WriteResult(ok=False, detail=requirement_not_found(number=number,
                                                                      language=lang),
                               refusal=NOT_FOUND)
        cfg = getattr(self.project, "product", None)
        # a second drop of a dropped text only settles what the first left behind
        first = req.status != "dropped"
        try:
            dropped = self._corpus_changed(self._checked_write(
                act=f"drop requirement {number}", kind="drop",
                text=f"REQ-{number:04d} {replaced}".strip(),
                seen=None, against=(), found=lambda item: WriteResult(ok=True, existed=True),
                write=lambda: drop_requirement(
                    docs_repo=ctx.link.docs_repo, clone_url=self._clone_url(ctx.link.docs_repo),
                    path=self._requirement_path(req),
                    number=number, dropped_by=actor, reason=reason, as_read=as_read,
                    replaced=replaced,
                    base=getattr(cfg, "docs_branch", "main"), language=recorded(self.project)),
                saved=_saved_in_the_repository))
            dropped = self._as_it_stands(dropped, number, "drop")
            if dropped.ok and first:
                # WHAT THE REQUIREMENT WAS BLOCKED ON IS SETTLED (K4): it will not be done
                from beeverforge.product import action_sessions, events

                action_sessions.settle_requirement(self.project, number, how="dropped",
                                                   by=actor, language=lang)
                events.requirement_gone(self.project, number, by=actor, said_in=said_in)
                closed = self._its_cards_said(
                    ctx.corpus, number, actor=actor, reason=reason, language=lang,
                    **({"its_own": True} if replaced == "restore" else {}))
                dropped = replace(dropped, also=f"{dropped.also} {closed}".strip())
            return dropped
        except Exception as exc:  # noqa: BLE001 — a chat listener must not see a traceback
            return _could_not(record_said("drop_failed", number=number, language=lang),
                              act=f"drop requirement {number}", cause=exc)

    def _its_cards_said(self, corpus, number: int, *, language: str | None, **who) -> str:
        """`_its_cards_go_too`, which never takes back that the requirement IS dropped: a board that
        failed is said as one that could not be read."""
        from beeverforge.product.voice import its_cards_are_closed

        try:
            return self._its_cards_go_too(corpus, number, language=language, **who)
        except Exception:  # noqa: BLE001 — the requirement is dropped, whatever its cards did
            log.error("BEEVERFORGE_CARDS_OF_A_DROPPED_REQUIREMENT project=%s requirement=%s",
                      getattr(self.project, "name", "?"), number, exc_info=True)
            return its_cards_are_closed([], [], unread=True, language=language)

    def _its_cards_go_too(self, corpus, number: int, *, actor: str, reason: str,
                          language: str | None, its_own: bool = False) -> str:
        """The open cards that carried out dropped requirement `number`, or one it had replaced,
        closed in the name of whoever dropped it; what was closed, what could not be, and what has
        begun, in one sentence. A card left open was picked up and its change merged after the
        promise was taken back. ONE THE FACTORY HAS TAKEN UP IS NOT CLOSED: its change may be merged
        already, and whoever asked for it was told that it will not be built. A fault stays: it says
        how the product is, not what was promised."""
        from beeverforge.contracts.project import before_its_code
        from beeverforge.lifecycle import a_job_began
        from beeverforge.product.voice import its_cards_are_closed

        def ends_at_it(cited: int | None) -> bool:
            if its_own:     # what it had replaced is back in force, and so are its cards
                return cited == number
            req = corpus.by_number(cited) if cited is not None else None
            end = corpus._chain_end(req) if req is not None else None
            return end is not None and end.number == number

        if before_its_code(self.project):
            return ""           # there is no board yet, and no card on it
        tickets, error = self._read_board(fresh=True, whole=True)
        if error:
            return its_cards_are_closed([], [], unread=True, language=language)
        gone, left, begun = [], [], []
        stages = self._stages(tickets)
        for card in sorted(tickets, key=lambda t: ref_sort_key(t.number)):
            if (card.state == "open" and ends_at_it(_cited_requirement(card.body))
                    and filed_by_the_product_role(card.body) != "defect"):
                try:
                    taken_up = (card.column and stages.get(card.column) not in (
                        self.FILING_KEY, self.QUEUE_KEY)) or a_job_began(self.project, card.number)
                except Exception:  # noqa: BLE001 — not known: a person closes it, never a guess
                    log.warning("BEEVERFORGE_CARD_START_UNREAD project=%s card=%s", getattr(
                        self.project, "name", "?"), card.number, exc_info=True)
                    left.append(ref_label(card.number))
                    continue
                if taken_up:
                    begun.append(ref_label(card.number))
                    continue
                closed = self._close_one(card.number, actor=actor, in_favour_of=None,
                                         reason=reason or f"REQ-{number:04d}")
                (gone if closed.ok else left).append(ref_label(card.number))
        return its_cards_are_closed(gone, left, begun, language=language)

    def prepare_supersede(self, number: int, by: int, *,
                          language: str | None = None) -> tuple[dict | None, str]:
        """Marking requirement `number` replaced by `by`, read BEFORE the yes (#1308): `(what the
        act is staged with, "")`, or `(None, why it would be refused)`, in `language` (the turn's
        when none). It holds what the question says: the two titles, what was agreed of each, and
        the open cards of the one that goes."""
        from beeverforge.product.voice import unavailable

        said_in = language or getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return None, unavailable(language=said_in)
        refused = replacement_refused(ctx.corpus, number, by, language=said_in)
        if refused is not None:
            return None, refused.detail
        old, new = ctx.corpus.by_number(number), ctx.corpus.by_number(by)
        cards, faults = self._open_cards_of(number)
        entry = {"number": number, "in_favour_of": by,
                 "title": old.title or old.slug, "by_title": new.title or new.slug,
                 "was_a_promise": old.is_promise, "by_is_a_promise": new.is_promise,
                 "as_read": both_digest(ctx.corpus, number, by),
                 "open_cards": cards, "open_faults": faults}
        return entry, ""

    def _open_cards_of(self, number: int) -> tuple[list[str] | None, list[str]]:
        """`(the open cards that carry requirement `number` out, the open faults against it)`, as
        the hourly repair of citations reads them (`_orphans`): it moves the first and leaves the
        second as they are. `(None, [])` when the board could not be read."""
        tickets, error = self._read_board()
        if error:
            return None, []
        of_it = [t for t in sorted(tickets, key=lambda t: ref_sort_key(t.number))
                 if t.state == "open" and _cited_requirement(t.body) == number]
        faults = [t for t in of_it if filed_by_the_product_role(t.body) == "defect"]
        return ([ref_label(t.number) for t in of_it if t not in faults],
                [ref_label(t.number) for t in faults])

    def supersede(self, number: int, *, by: int, actor: str, as_read: str = "",
                  said_in: str = "") -> WriteResult:
        """Mark requirement `number` replaced by `by`, which exists already (#1308): the act for a
        pair whose newer half was written with nothing said of the older one. A proposal marks what
        it replaces as it is written; this writes the same stamp, and no text.

        Gated like `drop`: it takes a requirement out of force. What would refuse it is read from
        the base it is written on (`supersede_requirement`), the two texts they read included
        (`as_read`)."""
        from beeverforge.product.voice import record_said

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        if not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        try:
            marked = self._corpus_changed(self._checked_write(
                act=f"mark requirement {number} replaced", kind="supersede",
                text=f"REQ-{number:04d}", seen=None, against=(),
                found=lambda item: WriteResult(ok=True, existed=True),
                write=lambda: supersede_requirement(
                    docs_repo=ctx.link.docs_repo, clone_url=self._clone_url(ctx.link.docs_repo),
                    number=number, by=by, asked_by=actor, requirements_dir=ctx.requirements_dir,
                    base=self.project.product.docs_branch, language=recorded(self.project),
                    spoken=lang, as_read=as_read),
                saved=_saved_in_the_repository))
        except Exception as exc:  # noqa: BLE001 — a chat listener must not see a traceback
            return _could_not(record_said("supersede_failed", number=number, language=lang),
                              act=f"mark requirement {number} replaced", cause=exc)
        if marked.ok:
            # WHAT IT WAS BLOCKED ON NEEDS NO ANSWER (K4): another requirement is in its place
            from beeverforge.product import action_sessions, events

            action_sessions.settle_requirement(self.project, number, how="replaced", by=actor,
                                               language=lang)
            events.requirement_gone(self.project, number, by=actor, said_in=said_in)
        return marked

    def confirm_capability(self, slug: str, *, actor: str) -> WriteResult:
        """A person of the product confirms a business capability — the ONLY act that makes one
        curated truth (ADR-0052 D19, #268 slice 3, `product/capabilities.py`).

        What is confirmed is either a flow the knowledge pipeline observed (`.okf/flows/`), written
        as the capability with its links as they were seen, or a capability file somebody wrote
        without a confirmation, flipped with who and when. Gated like every write that changes what
        the factory argues from: an authorised person (`may_act`), through the product's semaphore
        for its push. `actor` is the person's id, recorded in the file for whoever maintains it and
        never rendered into a conversation.

        NEVER FROM A TURN BY ITSELF. Nothing in a reply confirms a capability; this is reached by a
        person's own act (`product_confirm_capability` in the action catalogue), with their yes."""
        from beeverforge.knowledge.flows import FLOWS_DIRNAME, read_flows
        from beeverforge.knowledge.okf import OKF_DIRNAME
        from beeverforge.product.capabilities import (
            CAPABILITIES_DIR,
            confirm_in_repository,
            is_slug,
        )
        from beeverforge.product.voice import record_said

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        if not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        wanted = (slug or "").strip().lower()
        if not is_slug(wanted):
            # A NAME, NEVER A PATH: the slug is typed by a person and names the file written
            return WriteResult(ok=False, detail=record_said("not_a_capability", language=lang),
                               refusal=NOT_VALID)
        docs = Path(ctx.docs_path)
        flows = read_flows(docs / OKF_DIRNAME / FLOWS_DIRNAME)
        flow = flows.by_slug(wanted) if flows is not None else None
        written = (docs / CAPABILITIES_DIR / f"{wanted}.md").is_file()
        if flow is None and not written:
            return WriteResult(ok=False, refusal=NOT_FOUND,
                               detail=record_said("capability_not_found", language=lang))
        cfg = getattr(self.project, "product", None)
        try:
            return self._corpus_changed(self._checked_write(
                act=f"confirm capability {wanted}", kind="capability", text=wanted, seen=None,
                against=(), found=lambda item: WriteResult(ok=True, existed=True),
                write=lambda: confirm_in_repository(
                    docs_repo=ctx.link.docs_repo, clone_url=self._clone_url(ctx.link.docs_repo),
                    slug=wanted, flow=flow, confirmed_by=actor,
                    base=getattr(cfg, "docs_branch", "main"), language=recorded(self.project)),
                saved=_saved_in_the_repository))
        except Exception as exc:  # noqa: BLE001 — a chat listener must not see a traceback
            return _could_not(record_said("capability_failed", term=wanted, language=lang),
                              act=f"confirm capability {wanted}", cause=exc)

    def record_decision(self, number: int, *, decision: str, actor: str,
                        where: str = "", seen: int | None = None,
                        settles=(), criteria=None, instead_of=None,
                        knowing=None) -> WriteResult:
        """Write a decision taken AFTER the acceptance into the requirement's own register.

        Gated like every act that changes the document. Unlike `accept` and `drop` this adds to a
        requirement rather than changing what it promises — so it is allowed on any requirement
        that is still LIVE, agreed or not: decisions get taken while a text is still a proposal,
        and refusing to record those would push them back into the chat scrollback this exists to
        replace. A dropped or superseded requirement is refused, because writing into a document
        nobody is executing records a decision where nobody will look for it.

        `settles` are the open questions the decision answers (their own texts, named by index by
        the model that composed it): they leave `## Open questions` in the same commit.
        """
        from beeverforge.product.authoring import record_decision
        from beeverforge.product.voice import record_said, requirement_not_found

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        if not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        req = ctx.corpus.by_number(number)
        if req is None:
            return WriteResult(ok=False, detail=requirement_not_found(number=number,
                                                                      language=lang),
                               refusal=NOT_FOUND)
        if not req.is_live:
            return WriteResult(ok=False, detail=record_said("decision_on_retired", number=number,
                                                            language=lang),
                               refusal=NOT_WAITING)
        cfg = getattr(self.project, "product", None)
        try:
            # SAVED AT CONFIRMATION, UNDER THE SEMAPHORE (ADR-0051 D7, D10): two decisions saved at
            # once both land — the second clones after the first pushed — and the same decision
            # recorded moments ago from another conversation is said to exist, not written twice
            return self._corpus_changed(self._checked_write(
                act=f"record a decision on requirement {number}", kind="decision",
                text=_as_decided(number, decision, settles), seen=seen,
                found=lambda item: WriteResult(ok=True, existed=True, just_asked=True,
                                               ref=self._requirement_path(req),
                                               detail=record_said("decision_just_recorded",
                                                                  language=lang)),
                write=lambda: record_decision(
                    docs_repo=ctx.link.docs_repo, clone_url=self._clone_url(ctx.link.docs_repo),
                    path=self._requirement_path(req), number=number,
                    decision=decision, decided_by=actor, where=where, settles=tuple(settles or ()),
                    base=getattr(cfg, "docs_branch", "main"), language=recorded(self.project),
                    criteria=criteria, instead_of=instead_of, knowing=knowing),
                saved=_saved_in_the_repository))
        except Exception as exc:  # noqa: BLE001 — a chat listener must not see a traceback
            return _could_not(record_said("decision_failed", number=number, language=lang),
                              act=f"record a decision on requirement {number}", cause=exc)

    def record_answer(self, *, about: str, question: str, answer: str, said_by: str,
                      where: str, requirement: int | None = None,
                      settles=()) -> WriteResult:
        """A person answered, on the factory's own card, a question the factory asked there
        (ADR-0048 §6) — write it into the product's context in THEIR name.

        NOT GATED BY `may_act`, AND THE REASON IS WHAT THE WRITE IS. `record_decision` asks
        whether the ACTOR may change the document, because the actor is a person acting through
        the channel. Here the actor is the factory recording what a person wrote where the factory
        asked them to write it — provenance, not authorisation; the requester of a card is not on
        the product allowlist on any deployment, and gating on it would have refused every answer
        (ADR-0048, refutation 1). `said_by` is stored verbatim: it is a tracker identity, and the
        `<@…>` a chat mention wears would render as a broken tag in the client's own document.

        When the card cites a live requirement the answer is a decision on it; otherwise it is a
        fact about `about` (the file the question was about), `aprendido`, attributed. A term the
        context already holds is answered with `existed=True` — the caller reads that as recorded,
        which it is."""
        from beeverforge.product.authoring import record_decision, record_fact
        from beeverforge.product.voice import record_said

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        who = (said_by or "").strip() or "unknown"
        text = " ".join((answer or "").split())
        cfg = getattr(self.project, "product", None)
        base = getattr(cfg, "docs_branch", "main")
        try:
            if requirement is not None:
                req = ctx.corpus.by_number(requirement)
                if req is not None and req.is_live:
                    said = f"{' '.join(question.split())} — {text}"
                    return self._corpus_changed(self._checked_write(
                        act="record an answer given on the card", kind="decision",
                        text=_as_decided(requirement, said, settles), seen=None,
                        found=lambda item: WriteResult(ok=True, existed=True),
                        write=lambda: record_decision(
                            docs_repo=ctx.link.docs_repo,
                            clone_url=self._clone_url(ctx.link.docs_repo),
                            path=self._requirement_path(req), number=requirement,
                            decision=said, decided_by=who, where=where, base=base,
                            settles=tuple(settles or ()), language=recorded(self.project)),
                        saved=_saved_in_the_repository))
            term = (about or "").strip()[:120] or " ".join(question.split())[:120]
            existing = ctx.domain.get(term)
            if existing is not None:
                # WHAT IS WRITTEN, NEVER WHO SAID IT (#266 slice 4, ADR-0051 D9) — `note_fact`'s
                # rule, which this sentence missed: it is posted on the card, to its requester,
                # and whoever told the context this term is not theirs to learn from it
                return WriteResult(ok=False, refusal=ALREADY_THERE, existed=True,
                                   detail=record_said("fact_known", term=term,
                                                      body=existing.body[:160], language=lang))
            return self._checked_write(
                act="record an answer given on the card", kind="fact", text=term, seen=None,
                found=lambda item: WriteResult(ok=False, refusal=ALREADY_THERE, existed=True,
                                               detail=record_said("answer_just_noted", term=term,
                                                                  language=lang)),
                write=lambda: record_fact(
                    docs_repo=ctx.link.docs_repo, clone_url=self._clone_url(ctx.link.docs_repo),
                    term=term, body=text, said_by=who, where=where, base=base,
                    language=recorded(self.project)),
                saved=_saved_in_the_repository)
        except Exception as exc:  # noqa: BLE001 — the sweep reads the result; never a traceback
            return _could_not(record_said("answer_failed", term=about, language=lang),
                              act="record an answer given on the card", cause=exc)

    def what_it_lacks(self, requirement, titles):
        """What `requirement` lacks of the parts `titles` somebody named (`lacking.of`)."""
        from beeverforge.product import lacking

        return lacking.of(self, requirement, titles)

    def file_issues(self, requirement, *, actor: str, tracker=None, board=_UNSET,
                    conversation: str = "", requester: str = "", documents=None,
                    rounds_left: int = 0, asked_for: bool = True) -> list[WriteResult]:
        """Break a requirement into issues and file them into Backlog, each citing its source.

        One result per issue, in order, so a partial failure is visible per item rather than
        collapsing into "something went wrong" — the caller reports exactly which ones landed.

        `conversation` and `requester` are where, and by whom, the requirement was asked for — read
        off what they staged (`confirm._whose`) — so its delivery is announced there (#267 slice
        3). A filing that knows neither — a panel button, a CLI verb — is announced to the room.

        WHO WRITES THE CARDS IS `cards.author` (flow v2 S3, ADR-0054 as amended): the tech-lead's
        harness with its own instructions by default, the product role under `author: product`.
        The floor and the judge are the same either way, and the judge is on the reviewer's axis,
        so it is never the author. `documents` are what a person gave in the conversation and the
        requirement depends on (`from_chat.FiledDocument`), handed to the breakdown so a card
        carries the part it needs.

        `rounds_left` is how many rounds of this breakdown follow this one (the breakdown's
        workflow runs them): a card only its writer can mend is asked for again on the next while
        one is left, and told to the operators when none is (`_not_vetted`). 0 for a caller that
        runs no other round.

        OF THE PARTS A PERSON NAMED AND CONFIRMED, WHEN THERE ARE ANY (`lacking.order`): those are
        filed and nothing else, and each has its result, filed or not. `asked_for` is whether a
        person asked for this breakdown: an acceptance's own is of the whole requirement, whose
        text may say more than it did when the parts were named."""
        ctx = self.context()
        if not ctx.available:
            return [self._cannot_see_the_product()]
        if not may_act(self.project, actor, via=self._via):
            return [WriteResult(ok=False, detail=unauthorized_message(self.project),
                                refusal=NOT_YOURS)]
        from beeverforge.product.voice import breakdown_said

        lang = getattr(self.project, "language", None)
        # THE SINK ASKS AS WELL AS THE DOORS (#992), the rule `break_down` keeps for a reading of
        # the code: every door into a breakdown already says a product with no code repository
        # waits, and this is what stops the door nobody has written yet — before a model is asked
        # to draft cards nothing could be worked in, and before a tracker is built for nothing.
        from beeverforge.contracts.project import before_its_code

        if before_its_code(self.project):
            from beeverforge.product.voice import breakdown_waits_for_code

            # NOT WAITING (#908's word, 409): the requirement is there, and the product's state —
            # no code repository yet — does not admit a breakdown now; `perform` answers the
            # rows that need the code with the same CONFLICT
            return [WriteResult(ok=False, refusal=NOT_WAITING, waits_for_code=True,
                                detail=breakdown_waits_for_code(
                                    number=getattr(requirement, "number", 0), language=lang))]
        from beeverforge.product.before_code import onboarding_missing_step

        step = onboarding_missing_step(self.project)
        if step:
            from beeverforge.product.voice import breakdown_waits_for_onboarding

            return [WriteResult(ok=False, refusal=NOT_WAITING, waits_for_code=True,
                                detail=breakdown_waits_for_onboarding(
                                    number=getattr(requirement, "number", 0), step=step,
                                    language=lang))]

        # THE BOARD, READ ONCE AND USED TWICE. `_role()` puts it in the decomposition's prompt and
        # this set verifies every `already_on_board` the decomposition answers with. Priming
        # `_board_tickets` here is what keeps it ONE read: `_board_columns()` finds it loaded and
        # does not go back to the forge.
        #
        # VERIFIED AGAINST EXACTLY WHAT THE ROLE WAS SHOWN. `_board_columns()` prefers the tickets
        # already in hand over a fresh read, so deriving this from anything else would let the
        # prompt and the check disagree — the role would name a card the prompt listed and the
        # filing would call it unknown and duplicate it, which is the very defect being closed.
        #
        # `None` means the board could not be read AT ALL, the same vocabulary `_board_columns`
        # uses. An EMPTY board is a board we can vouch for; one we could not read lets us vouch
        # for nothing, and those two must never collapse into one value.
        #
        # READ WHOLE, AND CUT HERE TO THE NEWEST THE ROLE IS SHOWN: the cards that wait on a part
        # of this requirement are of any requirement and of any age, and each of them is told.
        from beeverforge.product.board import newest

        whole, board_error = self._read_board(whole=True)
        tickets = newest(whole)
        on_board = (None if board_error else
                    {str(t.number): str(getattr(t, "column", "") or "").strip() for t in whole})
        if not board_error:
            self._board_tickets = tickets
        shown = self._board_tickets or (None if board_error else tickets)
        if board_error:
            whole = list(shown or ())
        known_open: set[str] | None = (
            None if shown is None else {t.number for t in shown if t.state != "closed"})
        # THE CARDS THAT ALREADY EXECUTE THIS REQUIREMENT, AS A FACT (#563 slice 18d, ADR-0051 D18
        # item 4): read from their `## Source`, OPEN AND CLOSED — a closed card delivered its part,
        # and a breakdown of a delivered requirement must not file that work again. The
        # decomposition is handed them in their own words (#567), and a front it says one of them
        # carries is verified against them, closed ones included.
        # OF ANY AGE: one past the newest the role is shown still carries its part
        carrying = None if shown is None else _executing(whole, requirement.number,
                                                         path=getattr(requirement, "path", ""))
        # A CARD CLOSED AS NOT DELIVERED CARRIES NOTHING (`ports.withdrawn`, the one rule the
        # platform has for it): the writer is not shown it as a card that does the work, and its
        # claim "already on #N" is never honoured for it. A card closed as done still covers.
        from beeverforge.lifecycle.ports import withdrawn

        carrying_work = (None if carrying is None
                         else [t for t in carrying if not withdrawn(t)])
        # …AND ONE WRITTEN FROM AN EARLIER TEXT CARRIES NOTHING OF THIS ONE YET: the writer is told
        # apart which those are, and each front it says is for one is written over that card
        from beeverforge.product import new_text

        earlier = new_text.earlier_of(carrying_work)
        if known_open is not None:
            known_open = ({t.number for t in shown if t.state != "closed" and not withdrawn(t)}
                          | {t.number for t in carrying_work or []})

        sandbox, ws = self._workspace()
        from beeverforge.product.cards import AUTHOR_TECHLEAD, author_of

        author = author_of(getattr(self, "project", None))

        issues_for = (self._role(author=author) if author == AUTHOR_TECHLEAD
                      else self._role()).issues_for
        sources = self._sources()
        # WHAT AN EARLIER BREAKDOWN LEFT OUT, by name: the role is asked for exactly that, and what
        # it files for a part is given to the cards that wait on it (`_the_waiting_are_settled`)
        missing = _parts_missing(self, requirement.number, whole,
                                 path=getattr(requirement, "path", ""))
        from beeverforge.product import lacking

        try:
            named = (lacking.order(self, requirement, whole, missing, unread=bool(board_error))
                     if asked_for else None)
        except Exception as exc:  # noqa: BLE001 — not read is not "nobody named a part"
            return [_could_not(breakdown_said("parts_unread", language=lang),
                               act="break a requirement into work", cause=exc)]

        def ended(result: WriteResult) -> list[WriteResult]:
            """The breakdown ended whole with `result`, said of each part it was to file."""
            return [result] if named is None else [
                *lacking.each_part(result, [p[0] for p in missing]), *named.carried]

        if named is not None:
            missing = named.parts
            if not missing:
                # EVERY PART NAMED GOT ITS CARD SINCE: nobody is asked to write one
                _the_waiting_are_settled(
                    self, requirement, whole, missing, [], [], [],
                    tracker=tracker or self._tracker(), board=self._board_or_default(board))
                return named.carried
        apart = bool(earlier) and named is None and _takes(issues_for, "earlier")
        inputs = _breakdown_inputs(
            self, issues_for, [t for t in carrying_work if t not in earlier] if apart
            else carrying_work, sources, missing, only=named is not None)
        if apart:
            inputs["earlier"] = earlier
        if documents is None:
            documents = _documents_named_by(self, requirement,
                                           getattr(ctx, "docs_path", ""))
        if documents and _takes(issues_for, "documents"):
            inputs["documents"] = documents
        drafts = issues_for(
            sandbox=sandbox, workspace=ws, requirement=requirement, sources=sources, **inputs)
        if not drafts.ok:
            # the ROLE's own words about its harness, and they used to be the client's sentence
            return ended(_could_not(breakdown_said("unbroken", language=lang),
                                    act="break a requirement into work", cause=drafts.error))

        tracker = tracker or self._tracker()
        board = self._board_or_default(board)   # ADR-0030: production never used to pass one
        # NOT ONE CARD OF IT WHERE A NEW CARD IS BORN IN THE QUEUE (#536): said once, for the
        # whole breakdown, and nothing of it written
        held = self._born_in_the_queue(tracker, board, act="break a requirement into work")
        if held is not None:
            return ended(held)
        # THE FLOOR KNOWS WHAT THE PROJECT CAN PROVE AND WHAT IS ON THE BOARD (S1 check (c), wired
        # in S3): the gates the sources declared, read once for the prompt above, and the board
        # this breakdown already read. Handed only to a vetter that takes them.
        chosen = (lacking.Chosen(fronts=list(drafts.issues)) if named is None
                  else lacking.only_those(drafts.issues, [p[0] for p in missing]))
        fronts = chosen.fronts
        titled = [f.title.strip() for f in fronts]
        filed: dict[int, WriteResult] = {}

        def beside(draft) -> list:
            """THE BREAKDOWN AS THE WRITER OF `draft` IS SHOWN IT when its card is written again
            (`cards.Front`): every front by its position, with its card's number once it has one —
            and the cards of the requirement filed before, which a later round's list leaves out."""
            from beeverforge.product.cards import Front
            listed = [Front(f.title.strip(), position=i + 1, own=f is draft,
                            ref=filed[i].ref if i in filed and filed[i].ok else "")
                      for i, f in enumerate(fronts)]
            named = {canonical_ref(f.ref) for f in listed}
            return listed + [Front(str(t.title or "").strip(), ref=ref_label(t.number))
                             for t in carrying or () if canonical_ref(t.number) not in named
                             and t not in earlier]

        wanted = {"gates": _gates_known(inputs.get("rules")),
                  "board": None if shown is None else {str(t.number): str(t.state or "")
                                                       for t in shown},
                  "author": author, "fronts": beside}
        vet = self._vetter(requirement, tracker,
                           **{k: v for k, v in wanted.items() if _takes(self._vetter, k)})
        from beeverforge.product.cards import BREAKDOWN_BUDGET_SECONDS

        started = time.monotonic()
        # A FRONT IS FILED AFTER THE FRONTS IT BUILDS ON (#576), AND WHEN ONE OF THEM WAS NOT FILED
        # IT IS FILED WAITING ON IT (#487). A DECISION, REVERSING #576's HOLD: #576 held every
        # front standing on one that was refused, ran out of time or failed to file, because a run
        # had filed the second front of a refused first one and the pre-flight parked it a move
        # later. Held, the work was lost from the board — one requirement filed 1 card out of 6 —
        # and the reply was a chain of "held" sentences. A front filed waiting goes through the
        # same review and the same Backlog door as any other, and its card names the front it
        # waits on (`waiting_section`). #576's concern is kept: the breakdown never
        # queues or promotes a card, and no pre-flight runs a Backlog card, so none parks it. The
        # front named is the ROOT not filed: down a chain, every waiting front names the refused
        # one. A waiting front that is itself refused is its own front not filed. The decomposition
        # says what each front builds on (`IssueDraft.builds_on`); the results keep its order,
        # whatever order they were filed in, and each carries its front's whole title.
        root: dict[int, int] = {}
        put_off: set[int] = set()
        fence = _Fence(self, requirement.number, carrying, getattr(requirement, "path", ""))
        from beeverforge.runtime import circles

        # NO CARD OF A CIRCLE OF WAITS IS FILED: its writer is asked what is wrong before anything
        # of it reaches the board, and what is still in a circle is refused with the circle named
        waits_of = _Waits(shown, titled, default_repo=circles.repo_of(self.project))
        left = _filing_order(fronts)
        while left:
            index = left.pop(0)
            draft = fronts[index]
            if index in chosen.beside:
                filed[index] = _beside_the_parts(draft, lacking.card_for(
                    draft, known_open, named.there), lang)
                continue
            circle = waits_of.circle(fronts, index)
            if circle and _the_circle_is_mended(self, waits_of, fronts, circle, requirement,
                                                author):
                left = _filing_order(fronts, filed)
                continue
            if circle:
                filed[index] = _not_vetted(
                    self.project, draft, waits_of.said(fronts, circle), lang,
                    requirement=requirement, filing=_Filing(rounds_left=rounds_left,
                                                            conversation=conversation))
            elif fence.stopped is not None:
                # A CARD OF THIS REQUIREMENT APPEARED WHILE IT WAS BROKEN DOWN, and every front not
                # yet filed is held, naming it: the next breakdown starts from the list that now
                # includes it
                filed[index] = fence.held(draft)
            elif _time_left(BREAKDOWN_BUDGET_SECONDS, since=started) < 0:
                # PAST THE BUDGET, NOTHING NEW IS STARTED (review of #390): the fronts not reached
                # are said, and nothing of them was written
                filed[index] = _not_reached(draft, lang, rounds_left=rounds_left,
                                            asked_for=asked_for)
            else:
                waits = _waited_on(draft, filed, root)
                waiting_on = fronts[waits].title.strip() if waits is not None else ""
                # THE BASES FILED, DECLARED AS DATA (lot 3 S2): `_filing_order` filed them first,
                # so their refs are known; the prose above stays for a base that was not filed
                bases = tuple(filed[b - 1].ref for b in getattr(draft, "builds_on", None) or []
                              if b - 1 in filed and filed[b - 1].ok and filed[b - 1].ref)

                def again(vetted, index=index) -> None:
                    fronts[index] = vetted
                    put_off.add(index)

                result = self._file_one(draft, requirement, tracker, board, vet=vet,
                                        known_open=known_open,
                                        filing=_Filing(actor, fence, waiting_on, bases,
                                                       waits_by=_decider(author),
                                                       rounds_left=rounds_left,
                                                       conversation=conversation,
                                                       requester=requester,
                                                       written_again=again,
                                                       vetted=index in put_off,
                                                       on_board=on_board,
                                                       earlier=new_text.refs_of(earlier)))
                if result is None:
                    # ITS SECOND DRAFT BUILDS ON OTHER FRONTS: it takes its place among the ones
                    # not filed yet, as a first draft that said so would have (`_filing_order`) —
                    # after a later one it needs. It is not reviewed again
                    left = _filing_order(fronts, filed)
                    continue
                filed[index] = result
                fence.filed(result)
                # A CARD ALREADY ON THE BOARD IS NOT WAITING (review of PR #867): its body never got
                # the waiting mark, so the queue offers it — the summary must not say it waits
                if waits is not None and filed[index].ok and not filed[index].existed:
                    root[index] = waits
        filed = {index: _as_front(result, fronts, index, root.get(index))
                 for index, result in filed.items()}
        # THE PART EACH FRONT IS: what a person named, or, for the whole breakdown, which of the
        # parts recorded as missing it says it completes — and for a card that was there already,
        # the criterion of it that covers the part, quoted (`lacking.quote`)
        part_of = chosen.part if named is not None else lacking.answers(
            fronts, [p[0] for p in missing])
        results = [filed[index] if index not in part_of
                   else replace(filed[index], part=part_of[index],
                                criterion=lacking.quote(whole, filed[index].ref, part_of[index])
                                if filed[index].ok and filed[index].existed else "")
                   for index in range(len(fronts))]
        # THE PARTS ITS WRITER LEFT OUT, each said, and asked for again while a round is left
        unwritten = [replace(_not_vetted(
            self.project, _ByTitle(part), breakdown_said("unwritten", language=lang),
            lang, requirement=requirement,
            filing=_Filing(rounds_left=rounds_left, conversation=conversation)),
            front=part, part=part) for part in chosen.unwritten]
        self._open_delivery(requirement, results, by=actor, tracker=tracker,
                            conversation=conversation, requester=requester)
        _the_waiting_are_settled(self, requirement, whole, missing, fronts, titled, results,
                                 tracker=tracker, board=board)
        if any(r.unreached for r in results):
            limits.reached("breakdown.time", str(getattr(self.project, "name", "") or ""),
                           shown=sum(not r.unreached for r in results), of=len(results),
                           what="cards")
        # THE PARTS RECORDED AS MISSING THAT A CARD CARRIES BY ITS TITLE NOW were not asked for,
        # and are answered for here, with the card
        carded = (lacking.carded_by_title(self, requirement, whole) if named is None else [])
        return _with_what_was_left_out(
            drafts, [*results, *unwritten, *(named.carried if named is not None else ()), *carded],
            lang)

    def compose_card(self, *, request: str, conversation: str = "", reply: str = "",
                     intake: str = "", title: str = "", answered=None, kind: str = "ticket",
                     language: str | None = None, replacing: str = ""):
        """The card a person asked for, drafted from the conversation, checked and judged — a
        `cards.Composed` — before anything is staged for their yes (#383).

        READ-ONLY, LIKE `draft`: it writes nothing, and nothing here runs under the product's
        semaphore. The product role's engine drafts, and the judge stands on the reviewer's axis
        (`cards.build_judge`); both in a room with nothing to open (`cards.in_a_room`), because
        the prompt carries the conversation the card is written from. The template and the rubric
        are the product's when its context repository carries them.

        IN THE CONVERSATION'S LANGUAGE (#429): `language` is the one the engine's frames around
        the card are chosen in, and the project's when a caller has none — the layout, the
        drafter's instruction and the floor all follow it, so the card reads in the language of
        the question under it."""
        from beeverforge.product import cards

        lang = language or recorded(self.project)
        ctx = self.context()
        if not ctx.available:
            return cards.Composed()
        harness = self._agent
        if harness is None:
            from beeverforge.adapters.agent import build_product

            harness = build_product(self.project)
        draft = cards.as_json(cards.in_a_room(self.project, harness, cards.DRAFT_PHASE))
        judge = self._card_judge(harness)
        facts = known.of(self)

        return cards.compose(
            draft=draft, judge=judge,
            rubric=cards.load_rubric(ctx.docs_path),
            template=cards.load_template(ctx.docs_path, kind, lang),
            conversation=conversation, request=request, reply=reply, intake=intake, title=title,
            project_name=getattr(self.project, "name", "") or "", answered=answered, kind=kind,
            language=lang, replacing=replacing,
            # WHERE THIS PROJECT'S DESIGN RECORDS LIVE, told to the drafter and held by the floor
            records=facts.home, known=facts.rule())

    def _ticket_refused(self, name: str, described: str, card: str, ctx) -> WriteResult | None:
        """Why a requested card is not filed as it is — its title missing or too long, or the work
        of an accepted requirement — or None. ONE CHECK, ASKED TWICE: before the person is asked
        (`refused_before`) and before the card is written."""
        from beeverforge.product.cards import TITLE_LIMIT
        from beeverforge.product.voice import _pick

        said = _pick(_FILING, getattr(getattr(self, "project", None), "language", None))
        if not name:
            return WriteResult(ok=False, refusal=NOT_VALID, detail=said["no_title"])
        if len(name) > TITLE_LIMIT:
            # NEVER SLICED (#383): a cut title is one nobody confirmed. The gesture's card is
            # checked against the bound before it is staged, so this refuses only a caller that
            # wrote a title by hand — and says so, rather than filing the first 80 characters.
            return WriteResult(ok=False, refusal=NOT_VALID,
                               detail=said["title_too_long_ticket"].format(limit=TITLE_LIMIT))
        # A CARD FOR AN ACCEPTED REQUIREMENT IS ITS BREAKDOWN'S (#563 slice 18c, ADR-0051 D18 item
        # 4): asked before anything is written, and never filed here — BUT FOR THE RECORD OF ONE OF
        # ITS DECISIONS, which is no part of building it: a design record about an accepted
        # requirement was refused as work that its breakdown's cards carry, and none of them
        # writes it
        if self._records_a_decision(name, described, card):
            return None
        return self._held_for_its_requirement(f"{name}\n{described}", ctx)

    def _records_a_decision(self, name: str, described: str, card: str) -> bool:
        """Whether the requested card delivers the record of a decision, and changes no code
        (`delivery.records_a_decision`) — read from the card as it will be filed."""
        from beeverforge.adapters.tracker.parse import parse_ticket_body
        from beeverforge.product.delivery import records_a_decision

        ticket = parse_ticket_body(id="", title=name, body=card or described, repo="")
        found = records_a_decision(ticket, also=described)
        if found:
            log.info("BEEVERFORGE_PRODUCT_TICKET_IS_A_RECORD project=%s title=%r — it records a "
                     "decision, so no requirement's breakdown holds it",
                     getattr(getattr(self, "project", None), "name", "?"), name[:80])
        return found

    #: THE ACTS WHOSE WRITE MAY BE REFUSED FOR WHAT THE BOARD, THE CARD OR THE CORPUS SAYS, each
    #: with what asks it before the person is (`refused_before`). The acts that are not here are
    #: asked in their own branch of the engine (`engine._run_intent`), or have nothing to refuse:
    #: `tests/test_what_can_be_refused_is_refused_before_the_yes.py` names each.
    _ASKED_BEFORE = {"ticket": "_a_ticket_staged", "defect": "_a_defect_staged",
                     "close": "_a_close_staged", "waits": "_a_wait_staged",
                     "refine": "_a_refine_staged", "align": "_an_align_staged",
                     "instruct": "_an_instruction_staged"}

    def refused_before(self, entry: dict) -> str:
        """WHY A YES TO `entry` WOULD BE REFUSED, ASKED BEFORE THE PERSON IS — `""` when nothing is
        known against it.

        SEEN ON A DEPLOYMENT: a person asked for a card, read it whole, said yes, and only then was
        told the platform does not file it. The check was right to run at the write, where the
        board may have moved; it had to run before the question too. THE SAME CHECKS, never a
        second copy of them: each writer's own refusal, asked with nothing written.

        ONLY A DECISION IS SAID HERE (`WriteResult.refusal`). A board that could not be read refuses
        nothing before the yes — the write asks again, and says it then."""
        ask = self._ASKED_BEFORE.get(str(entry.get("kind") or ""))
        if not ask:
            return ""
        try:
            found = getattr(self, ask)(entry)
        except Exception as exc:  # noqa: BLE001 — not known is not refused: the write asks again
            log.warning("BEEVERFORGE_PRODUCT_NOT_ASKED_BEFORE project=%s kind=%s (%s) — the "
                        "proposal is staged, and what it meets is said at the write",
                        getattr(self.project, "name", "?"), entry.get("kind"), str(exc)[:160])
            return ""
        if found is None or not (found.refusal or found.existed):
            return ""
        log.info("BEEVERFORGE_PRODUCT_REFUSED_BEFORE project=%s kind=%s refusal=%s — nothing was "
                 "staged", getattr(self.project, "name", "?"), entry.get("kind"),
                 found.refusal or "already so")
        return found.detail

    def _a_ticket_staged(self, entry: dict) -> WriteResult | None:
        ctx = self.context()
        if not ctx.available:
            return None
        name = _in_repository_terms(self, str(entry.get("title") or "").strip().rstrip("."))
        described = _in_repository_terms(self, str(entry.get("described") or ""))
        return (self._ticket_refused(name, described, str(entry.get("card") or ""), ctx)
                or self._born_in_the_queue(self._tracker(), self._board(), act="file a ticket"))

    def _a_defect_staged(self, entry: dict) -> WriteResult | None:
        return self._born_in_the_queue(self._tracker(), self._board(), act="file a defect")

    def _a_close_staged(self, entry: dict) -> WriteResult | None:
        number = canonical_ref(entry.get("number"))
        return self._what_a_close_meets(number, canonical_ref(entry.get("in_favour_of")) or None,
                                        language=getattr(self.project, "language", None))[0]

    def _a_wait_staged(self, entry: dict) -> WriteResult | None:
        from beeverforge.adapters.tracker.parse import parse_ticket_body
        from beeverforge.product.voice import correction_refused, wait_cannot_be

        lang = getattr(self.project, "language", None)
        number = canonical_ref(entry.get("number"))
        waits = list(entry.get("depends_on") or ())
        refusal, card, _requirement, tickets = self._what_a_split_meets(
            number, only_the_waits=True, ctx=self.context(), language=lang)
        if refusal is not None:
            return refusal
        number = str(card.number)   # as the board spells it
        refusal = self._taken_up(number, (card.column or "").strip(), language=lang)
        if refusal is not None:
            return refusal
        # …the card's own waits with it, as the write reads them (`correct_split`)
        has = parse_ticket_body(id=f"#{number}", title="", body=card.body or "", repo="").depends_on
        bad = _a_wait_that_cannot_be(number, waits, tickets, stood=has,
                                     default_repo=self._source_repo())
        return None if not bad else WriteResult(
            ok=False, ref=f"#{number}", refusal=NOT_VALID,
            detail=correction_refused("dependency", number=number, language=lang,
                                      detail=wait_cannot_be(bad, language=lang)))

    def _a_refine_staged(self, entry: dict) -> WriteResult | None:
        return self._what_a_refine_meets(canonical_ref(entry.get("number")),
                                         language=getattr(self.project, "language", None))[0]

    def _an_align_staged(self, entry: dict) -> WriteResult | None:
        return self._what_an_align_meets(canonical_ref(entry.get("number")),
                                         language=getattr(self.project, "language", None))[0]

    def _an_instruction_staged(self, entry: dict) -> WriteResult | None:
        """What the card's own door would say to the write: an instruction is an `edited`."""
        from beeverforge.lifecycle.ports import Ports
        from beeverforge.lifecycle.table import CardEvent, allowed
        from beeverforge.product.voice import card_refused

        number = canonical_ref(entry.get("number"))
        seen = Ports(self.project, tracker=self._tracker(), board=self._board()).seen(number)
        if seen.cannot_tell or allowed(seen.state, CardEvent.EDITED, open_card=seen.open) is None:
            return None
        return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_WAITING, detail=card_refused(
            CardEvent.EDITED.value, state=seen.state.value if seen.state else "", ref=number,
            language=getattr(self.project, "language", None), column=seen.column))

    def _the_card_on_the_board(self, number: str, *, act: str, language):
        """`(refusal, card, every card)` — the read of the board every act on a card begins with:
        a board that could not be read (a failure, never a refusal) or a card it does not hold."""
        from beeverforge.product.voice import card_said

        tickets, error = self._read_board(whole=True)
        if error:
            return (_could_not(card_said("board_unreadable", language=language),
                               act=f"{act} #{number}", cause=error), None, [])
        card = next((t for t in tickets if t.number == number), None)
        if card is None:
            return (WriteResult(ok=False, refusal=NOT_FOUND, detail=card_said(
                "not_found", number=number, language=language)), None, tickets)
        return None, card, tickets

    def _held_for_its_requirement(self, text: str, ctx) -> WriteResult | None:
        """The requested card held, when it names an accepted requirement — or None to file it.

        ONE REQUIREMENT, TWO DOORS, THREE CARDS (#563). On a live run the conversation's requested
        card carried `(REQ-0066)` in its title and "the first two bullets of REQ-0066" in its body;
        it was checked by title alone, written as having no requirement behind it, and filed beside
        the breakdown's two cards for the same scope. THE WORK OF AN ACCEPTED REQUIREMENT IS FILED
        BY ITS BREAKDOWN ALONE, so this door never files it, and says what the requirement already
        has: a breakdown running, the open cards that execute it (their `## Source`), or neither —
        and then the breakdown is what is offered, never a free-standing card.

        A card naming no requirement, or only one that is not a promise, is free-standing by what
        it says, and is filed as before. Read from the card's own text, with no model."""
        from beeverforge.product.voice import ticket_held_for_its_requirement

        corpus = getattr(ctx, "corpus", None) if getattr(ctx, "available", False) else None
        if corpus is None:
            return None
        lang = getattr(getattr(self, "project", None), "language", None)
        for number in _requirements_named(text):
            requirement = corpus.by_number(number)
            if requirement is None or not requirement.is_promise:
                continue
            running = self._breakdown_running(number)
            cards = [] if running else self._cards_executing(number)
            missing = [title for title, _why, _cards in _parts_missing(
                self, number, self._read_board(whole=True)[0],
                path=getattr(requirement, "path", ""))] if cards else []
            log.info("BEEVERFORGE_PRODUCT_TICKET_HELD project=%s req=%s running=%s cards=%s "
                     "missing=%d — a requested card names an accepted requirement; nothing was "
                     "filed", getattr(self.project, "name", "?"), number, running,
                     ",".join(cards), len(missing))
            return WriteResult(ok=False, detail=ticket_held_for_its_requirement(
                number=number, running=running, cards=cards, missing=missing, language=lang),
                               refusal=NOT_WAITING)
        return None

    def _breakdown_running(self, number: int) -> bool:
        """Whether the requirement's breakdown runs now — False when the engine cannot be asked,
        which the log says: the card is held all the same, and the sentence names what is known."""
        from beeverforge.product import breaking

        try:
            return breaking.running_now(self.project, number)
        except Exception:  # noqa: BLE001 — the card is held either way; only the sentence differs
            log.warning("could not ask the engine whether REQ-%s of %s is being broken down",
                        number, getattr(self.project, "name", "?"), exc_info=True)
            return False

    def _live_path(self, number: int) -> str:
        """The file the corpus holds under `number` now — "" when none does."""
        return getattr(self.context().corpus.by_number(number), "path", "")

    def _cards_executing(self, number: int) -> list[str]:
        """The open cards whose `## Source` says they execute requirement `number`, as the board
        reads them — none when the board cannot be read, which `_read_board` reports. Only the
        cards filed from the file the corpus holds under `number` now (#490): one filed from a
        removed requirement under the same number is not this one's."""
        tickets, error = self._read_board(whole=True)
        if error:
            return []
        tickets = _cards_filed_from_the_file(tickets, self._live_path(number))
        return [ref_label(str(t.number)) for t in tickets or []
                if str(getattr(t, "state", "") or "open") != "closed"
                and _cited_requirement(getattr(t, "body", "") or "") == number]

    def cards_with_filing_key(self, proof: str) -> tuple[list[str], bool]:
        """`(cards, unreadable)` — the cards whose front matter carries exactly `proof` (#1171).

        The board read that settles a filing key left pending past its write bound: one card is
        the repeat to answer, two or more are ambiguous, and none means the earlier call never
        reached the tracker. A board that cannot be read is an error, never an empty list."""
        import hmac

        from beeverforge.adapters.tracker.parse import front_matter_of
        from beeverforge.contracts.refs import ref_label

        wanted = str(proof or "")
        if not wanted:
            return [], False
        try:
            summaries = self._tracker().list_tickets(state="all", limit=0)
        except Exception as exc:  # noqa: BLE001 — an unreadable board is an error, not an empty one
            log.warning("the board could not be read while settling a filing key (%s)",
                        type(exc).__name__)
            return [], True
        if summaries is None:
            return [], True
        wanted_bytes = wanted.encode("utf-8")
        found: list[str] = []
        for card in summaries:
            carried = str(front_matter_of(getattr(card, "body", "") or "").get("filing_key") or "")
            if carried and hmac.compare_digest(carried.encode("utf-8"), wanted_bytes):
                found.append(ref_label(getattr(card, "ref", "")))
        return found, False

    def file_ticket(self, *, title: str, described: str, reported_by: str, source: str = "",
                    tracker=None, board=_UNSET, seen: int | None = None,
                    card: str = "", conversation: str = "",
                    requester: str = "", filing_key: str = "") -> WriteResult:
        """Open the card a person asked for, as described — the first of the three verbs at the
        frontier (#33: create, reorder, move to `To Do`), and until now the one that did not exist:
        `file_defect` filed a broken promise and `breakdown` filed work from a matched gesture, and
        there was no "describe it to me and I will open it".

        SAME PEN AS A DEFECT, SAME GATE. It lands in Backlog, never `To Do` — starting the work
        spends money and that stays a person's call (ADR-0019 §5). The confirmation happened in the
        conversation; this method writes. Deduplicated by exact title like a defect, because a
        person who asks twice wants one card, and the reply says so. Answers with the URL, which is
        what #33 asks of every one of the three verbs.

        CHECKED AND FILED AS ONE STEP, UNDER THE PRODUCT'S SEMAPHORE (ADR-0051 D7). Two
        conversations asking for the same card at once both found nothing and both filed it. The
        title lookup and the create now happen inside the semaphore, and a card saved by another
        conversation after this one's check (`seen`) that is the same request comes back as it —
        linked, with nobody's name. The placement is after: the card exists, and where it sits
        is repairable.

        AND FOLLOWED UP WHERE IT WAS ASKED (#481). Every event about a card finds its requester
        through the card's open delivery loop (`events.requester_conversation`), and this verb
        opened none — so the person who asked was told nothing: not that the change was theirs to
        try, not that it shipped, not that it was withdrawn. A card asked for in a conversation
        (`conversation`, `requester`: the staged record's, as for a defect) now opens one; a card
        filed with no conversation — the panel's and the API's row — opens nothing, as before."""
        from beeverforge.product.authoring import ticket_body
        from beeverforge.product.voice import _pick
        lang = getattr(getattr(self, "project", None), "language", None)
        said = _pick(_FILING, lang)
        ctx = self.context()
        # the role's words, with its paths as the repository reads them (journey 0, #640)
        name = _in_repository_terms(self, title.strip().rstrip("."))
        described = _in_repository_terms(self, described)
        # A TITLE MISSING OR TOO LONG IS THE PERSON'S TO MEND, NOT A WRITE THAT FAILED (#908):
        # through `_could_not` an 81-character title answered 500 `failed` with a reference
        # (measured by the review of PR #970 on a647d604, 2026-10-20); it is `NOT_VALID`, a 400
        held = self._ticket_refused(name, described, card, ctx)
        if held is not None:
            return held
        tracker = tracker or self._tracker()
        # WHERE THE CARD WOULD BE BORN IS ASKED BEFORE IT IS WRITTEN (#536)
        board = self._board_or_default(board)
        held = self._born_in_the_queue(tracker, board, act="file a ticket")
        if held is not None:
            return held

        def _open() -> WriteResult:
            existing = None if filing_key else tracker.find_ticket(title=name)
            if existing:
                return WriteResult(ok=True, ref=str(existing), existed=True,
                                   url=self._issue_url(tracker, str(existing)),
                                   detail=said["ticket_exists"])
            made = tracker.create_ticket(
                title=name,
                body=ticket_body(described=described, reported_by=reported_by, source=source,
                                 docs_repo=ctx.link.docs_repo, card=card,
                                 language=recorded(self.project),
                                 filing_key=filing_key,
                                 requester_forge=forge_identity_for(
                                     getattr(self, "project", None), reported_by, tracker)))
            return WriteResult(ok=True, ref=str(made), url=self._issue_url(tracker, made))

        try:
            opened = self._checked_write(
                act="file a ticket", kind="ticket", text=name, seen=seen,
                against=() if filing_key else _CARD_KINDS,
                write=_open, saved=_saved_on_the_board, judge=self._same_as,
                found=_the_card_just_asked_for)
        except Exception as exc:  # noqa: BLE001 — a chat listener must never see a traceback
            return _could_not(said["ticket_failed"], act="file a ticket", cause=exc)
        if not opened.ok or opened.existed:
            return opened
        ref, url = opened.ref, opened.url
        from beeverforge import requester_record

        requester_record.record_opened(getattr(self, "project", None), ref,
                                       requester=requester or reported_by,
                                       conversation=conversation, via=getattr(self, "_via", ""))
        # THE TRACKER'S OWN REF, NEVER A NUMBER ONLY SOME TRACKERS MINT (#479): read as one, a
        # Jira key was 0 and the card was never placed — nor was that said, the warning below
        # sat inside the skipped block. The board port takes the provider's ref (C-05).
        key = canonical_ref(ref)
        board = self._board_or_default(board)
        detail = ""
        if key:
            # THE PROMISE GOES THROUGH THE DOOR WITH THE FILING (#414): a card asked for in a
            # conversation is owed its delivery there; one filed with none is owed nothing
            owed = (self._track_ticket(ref, title=name, conversation=conversation,
                                       requester=requester)
                    if str(conversation or "").strip() else None)
            # THE BOARD'S OWN NAME FOR THE KEY (#496) comes back with the answer — the one the
            # door placed it by, and the one the log says, because the person reading it looks
            # for that column on their board, not for the platform's word
            placed, column, retried = self._filed_through_the_door(
                str(ref), by=reported_by, tracker=tracker, board=board, owed=owed,
                just_filed=True)
            if not placed:
                log.warning("BEEVERFORGE_PRODUCT_TICKET_NOT_PLACED ref=%s column=%s — the card "
                            "exists but has no column, so the queue cannot see it until a person "
                            "places it", ref, column)
                detail = said["ticket_unplaced" if retried else "ticket_unplaced_by_hand"]
        return WriteResult(ok=True, ref=str(ref), url=url, detail=detail)

    def file_defect(self, *, restated: str, reported_by: str, violates: int | None,
                    severity: str = "", source: str = "", tracker=None,
                    board=_UNSET, seen: int | None = None, conversation: str = "",
                    requester: str = "", card: str = "", title: str = "",
                    linked: str = "", filing_key: str = "") -> WriteResult:
        """Register a broken promise as work — classified, citing the requirement it violates.

        A defect skips the requirement-drafting ceremony ON PURPOSE: the promise already exists;
        what is being recorded is that reality disagrees with it. It still lands in Backlog, never
        TO-DO — starting the fix spends money, and that stays a person's call (ADR-0019 §5). The
        confirmation happened in the conversation (the channel holds the one yes, exactly like a
        requirement's); this method is the pen, not the judgement.

        And it is FOLLOWED UP: a delivery loop opens on the filed issue, so the person who reported
        it is told — unprompted — that the fix shipped, when it ships and in the conversation they
        reported it in (`conversation`, `requester`: #267 slice 3). A bug report that vanishes into
        a board the client cannot see is indistinguishable from being ignored.

        `linked` names the cards a delivery that did not work was about (#448 slice 5): the defect
        says it came from them, and each of them says this defect followed it."""
        from beeverforge.product.authoring import defect_body
        from beeverforge.product.cards import TITLE_LIMIT
        from beeverforge.product.voice import _pick

        lang = getattr(getattr(self, "project", None), "language", None)
        said = _pick(_FILING, lang)
        ctx = self.context()
        # THE DRAFTED TITLE, WHOLE (#392), when the report went through the card loop; the first
        # 80 characters of what the person typed only for an entry staged before it did
        if title.strip():
            title = title.strip().rstrip(".")
            if len(title) > TITLE_LIMIT:
                # the person's to mend, as `file_ticket`'s (#908): `NOT_VALID`, never a failure
                return WriteResult(ok=False, refusal=NOT_VALID,
                                   detail=said["title_too_long_defect"].format(limit=TITLE_LIMIT))
        else:
            title = restated.strip().rstrip(".")[:80]
        # the role's words, with its paths as the repository reads them (journey 0, #640)
        title, restated = _in_repository_terms(self, [title, restated])
        tracker = tracker or self._tracker()
        # WHERE THE DEFECT WOULD BE BORN IS ASKED BEFORE IT IS WRITTEN (#536)
        board = self._board_or_default(board)
        held = self._born_in_the_queue(tracker, board, act="file a defect")
        if held is not None:
            return held

        def _open() -> WriteResult:
            # `by_number`, and INSIDE the guard. The first version called a `.get` the corpus
            # never had, so any defect that actually CITED a requirement — the case the answer
            # prompt explicitly asks her for — crashed before the try, reached the channel's
            # catch-all as a generic "broke" message, and the consumed confirmation was gone.
            cited = ctx.corpus.by_number(violates) if violates else None
            existing = None if filing_key else tracker.find_ticket(title=title)
            if existing:
                return WriteResult(ok=True, ref=str(existing), existed=True,
                                   detail=said["defect_exists"])
            made = tracker.create_ticket(
                title=title,
                body=defect_body(restated=restated, reported_by=reported_by,
                                 severity=severity, source=source, card=card,
                                 language=recorded(getattr(self, "project", None)),
                                 linked=linked, filing_key=filing_key,
                                 requester_forge=forge_identity_for(
                                     getattr(self, "project", None), reported_by, tracker),
                                 requirement=cited,
                                 # resolved, like every other citation this module writes: the
                                 # corpus's own field is a bare filename (`requirement_file`)
                                 requirement_path=(self._requirement_path(cited) if cited else ""),
                                 docs_repo=ctx.link.docs_repo,
                                 commit=ctx.docs_commit))
            return WriteResult(ok=True, ref=str(made), url=self._issue_url(tracker, made))

        try:
            # CHECKED AND FILED AS ONE STEP, like `file_ticket` and for its reason (ADR-0051 D7)
            filed = self._checked_write(
                act="file a defect", kind="defect", text=title, seen=seen,
                against=() if filing_key else _CARD_KINDS,
                write=_open, saved=_saved_on_the_board, judge=self._same_as,
                found=_the_card_just_asked_for)
        except Exception as exc:  # noqa: BLE001 — a chat listener must never see a traceback
            return _could_not(said["defect_failed"], act="file a defect", cause=exc)
        if not filed.ok or filed.existed:
            return filed
        ref = filed.ref
        from beeverforge import requester_record

        requester_record.record_opened(getattr(self, "project", None), ref,
                                       requester=requester or reported_by,
                                       conversation=conversation, via=getattr(self, "_via", ""))

        # KEYED ON THE TRACKER'S OWN REF, the placement and the follow-up alike (#479) — see
        # `file_ticket`: a Jira key was 0, so a reported defect was neither placed nor followed
        key = canonical_ref(ref)
        board = self._board_or_default(board)
        detail = ""
        if key:
            # THE DEFECT'S PROMISE GOES THROUGH THE DOOR WITH ITS FILING (#414)
            placed, column, retried = self._filed_through_the_door(
                str(ref), by=reported_by, tracker=tracker, board=board, just_filed=True,
                owed=self._track_defect(key, conversation=conversation, requester=requester))
            if not placed:
                # A `False` FROM THE BOARD IS THE INVISIBLE-CARD STATE, NOT A QUIETER SUCCESS.
                # `promote` checks this same bool; discarding it here meant a column-less card
                # that `readiness`/`propose_queue` (exact column match, no else-branch) can never
                # surface again — while the reply promised the client it was queued.
                log.warning("BEEVERFORGE_PRODUCT_DEFECT_NOT_PLACED ref=%s column=%s — the card "
                            "exists "
                            "but has no column, so the queue cannot see it until a person places "
                            "it", ref, column)
                detail = said["defect_unplaced" if retried else "defect_unplaced_by_hand"]
        if linked:
            self._said_on_the_delivered_cards(tracker, linked, ref, lang)
        return WriteResult(ok=True, ref=str(ref), detail=detail)

    @staticmethod
    def _said_on_the_delivered_cards(tracker, linked: str, ref: str, lang) -> None:
        """Each card a delivery that did not work was about says which defect followed it (#448
        slice 5) — the other half of the link, on the card a person opens first. A comment, never a
        state: the card stays delivered, and the defect is the work. Best-effort: the defect is
        filed, and a card that could not be told keeps its link in the defect's own body."""
        from beeverforge.product.authoring import defect_after_delivery_note

        for card in [r.strip() for r in str(linked).split(",") if r.strip()]:
            try:
                tracker.comment(card, defect_after_delivery_note(ref, language=lang))
            except Exception as exc:  # noqa: BLE001 — the defect is filed; its body links back
                log.info("the delivered card %s was not told of defect %s (%s)", card, ref, exc)

    def _track_defect(self, number: str, *, conversation: str = "",
                      requester: str = "") -> dict:
        """A delivery loop on the fix, so 'consertamos o que você reportou' gets said unprompted —
        in the conversation it was reported in, when there is one (#267 slice 3). RETURNED, NOT
        WRITTEN: it is the promise the defect's filing opens through the card's door (#414).

        Subject `defeito-<ref>` rather than a requirement number: the loop closes when THIS issue
        closes, and the sweep's delivered() pass already knows how to watch a set of issues. The
        ref is the tracker's own — `defeito-88` on GitHub, `defeito-CONT-412` on Jira (#479)."""
        return _owed(f"defeito-{number}", {"defect": "1"}, conversation=conversation,
                     requester=requester)

    def _track_requirement(self, number, cards, *, conversation: str = "",
                           requester: str = "", path: str = "", commit: str = "") -> dict:
        """A delivery loop on a requirement's work, so "está pronto" is said when ALL of it is
        delivered — in the conversation it was asked in, when there is one (#267 slice 3).
        RETURNED, NOT WRITTEN: every card of the breakdown carries it through its door as
        `promised`, and the first card the door admits opens it (ADR-0055, amended 2026-10-04,
        #414).

        Subject: the requirement's number, as it always was — the sweep, the agenda and the
        announcement read it so. `issues`: EVERY card of the breakdown, filed or reused, so the
        promise is the same whichever card opens it.

        `path` and `commit`: WHERE IT WAS FILED FROM (#490), as the cards' `## Source` cites it — a
        number is reused when its requirement is removed, so the loop is resolved by these
        (`followup.requirement_of`), never by the number alone."""
        from beeverforge.product.followup import filed_marks

        return _owed(str(number), {"issues": ",".join(str(c) for c in cards),
                                   **filed_marks(path, commit)},
                     conversation=conversation, requester=requester)

    def _track_ticket(self, ref: str, *, title: str = "", conversation: str = "",
                      requester: str = "") -> dict:
        """A delivery loop on a card a person asked for (#481), so the events about it — the
        change is theirs to try, it is in the product, it was withdrawn — are said to them, in the
        conversation they asked in. RETURNED, NOT WRITTEN: the card's filing opens it through the
        card's door (#414).

        `ticket` BESIDE A DEFECT'S `defect`: the staged kind that filed it, which is what every
        sentence the loop leads to reads, so none of them calls the card a requirement. The title
        travels because nothing else on the loop says what the card is.

        KEYED ON THE TRACKER'S OWN REF, never on a number only some trackers mint: the ledger
        compares refs as the provider wrote them (`events.issues_of`, C-05)."""
        ref = canonical_ref(ref)
        return _owed(f"cartao-{ref}", {"ticket": "1", "title": str(title or "")[:120]},
                     conversation=conversation, requester=requester)

    def note_fact(self, *, term: str, body: str, said_by: str, where: str = "",
                  seen: int | None = None) -> WriteResult:
        """Write down one thing somebody said about the business — as `aprendido`, attributed.

        Refuses to silently overwrite: a term that already exists is answered with what is written,
        because two versions of the same fact is worse than either. Status stays `aprendido`
        (never `confirmado` from a chat message — domain.py's discipline), so recording this hands
        nothing new to the factory to defend."""
        from beeverforge.product.authoring import record_fact
        from beeverforge.product.voice import just_noted, record_said

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        existing = ctx.domain.get(term)
        if existing is not None and " ".join(existing.body.split()).startswith(
                " ".join((body or "").split())):
            # THE SAME THING AGAIN: nothing changes. WHAT IS WRITTEN, NEVER WHO SAID IT (ADR-0051
            # D9): its teller is not this person's to learn from a refusal
            return WriteResult(
                ok=False, refusal=ALREADY_THERE, existed=True,
                detail=record_said("fact_known", term=term, body=existing.body[:160],
                                   language=lang))
        try:
            return self._checked_write(
                act="record a fact", kind="fact", text=term, seen=seen,
                found=lambda item: WriteResult(
                    ok=False, refusal=ALREADY_THERE, existed=True, just_asked=True,
                    detail=just_noted(term=term, language=lang)),
                write=lambda: record_fact(
                    docs_repo=ctx.link.docs_repo,
                    clone_url=self._clone_url(ctx.link.docs_repo),
                    term=term, body=body, said_by=said_by, where=where,
                    base=getattr(self.project.product, "docs_branch", "main"),
                    language=recorded(self.project), replaces=existing),
                saved=_saved_in_the_repository)
        except Exception as exc:  # noqa: BLE001
            return _could_not(record_said("fact_failed", term=term, language=lang),
                              act="record a fact", cause=exc)

    def forget_fact(self, *, term: str, actor: str) -> WriteResult:
        """Take a fact of the business out of the product's record. Gated like the write of one:
        `existed` when no such fact was there."""
        from beeverforge.product.authoring import forget_fact
        from beeverforge.product.voice import record_said

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        if not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        if ctx.domain.get(term) is None:
            return WriteResult(ok=True, existed=True, ref=term)
        try:
            return self._checked_write(
                act="take a fact out", kind="fact", text=f"forget {term}", seen=None,
                found=lambda item: WriteResult(ok=True, existed=True, ref=term),
                write=lambda: forget_fact(
                    docs_repo=ctx.link.docs_repo, clone_url=self._clone_url(ctx.link.docs_repo),
                    term=term, base=getattr(self.project.product, "docs_branch", "main"),
                    language=recorded(self.project)),
                saved=_saved_in_the_repository)
        except Exception as exc:  # noqa: BLE001
            return _could_not(record_said("fact_failed", term=term, language=lang),
                              act="take a fact out", cause=exc)

    def record_distillate(self, *, path: str, text: str, after: str) -> WriteResult:
        """Write one conversation's distillate into the context repository (#269 slice 3, ADR-0053
        D4) — THROUGH THE PRODUCT'S SEMAPHORE, like every write of its record: the clone, the
        once-per-span check and the push are one step (`authoring.record_distillate`), and the
        model that distilled it ran before, outside the lock (`product/distil.py`).

        Nobody confirmed it and nobody is asked: it is a reading, cited as evidence and never made
        a decision or a requirement except by a person's confirmation (ADR-0053 D14) — which is
        why it is declared among the writes that do not ask `may_act` (the module's docstring)."""
        from beeverforge.product.authoring import record_distillate
        from beeverforge.product.voice import record_said

        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        cfg = getattr(self.project, "product", None)
        try:
            return self._checked_write(
                act="distil a conversation", kind="distillate", text=path, seen=None, against=(),
                found=lambda item: WriteResult(ok=True, existed=True, ref=path),
                write=lambda: record_distillate(
                    docs_repo=ctx.link.docs_repo, clone_url=self._clone_url(ctx.link.docs_repo),
                    path=path, text=text, after=after,
                    base=getattr(cfg, "docs_branch", "main")),
                saved=_saved_in_the_repository)
        except Exception as exc:  # noqa: BLE001 — the pass reads it again at the next tick
            return _could_not(record_said("distillate_failed",
                                          language=getattr(self.project, "language", None)),
                              act="distil a conversation", cause=exc)

    def file_document(self, *, name: str, data: bytes, brought_by: str,
                      conversation: str) -> WriteResult:
        """File one file from a conversation into the product's documents (#336): committed to
        `from-chat/` in the context repository (`authoring.file_document`) THROUGH THE PRODUCT'S
        SEMAPHORE, like every write of its record. The caller has checked the person may write:
        filing is a write: an admin's yes (`may_act`), or the yes of the person who shared the file
        themselves (`confirm._their_own_files`)."""
        from datetime import UTC, datetime

        from beeverforge.product.authoring import file_document
        from beeverforge.product.index.items import conversation_digest
        from beeverforge.product.voice import record_said

        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        cfg = getattr(self.project, "product", None)
        now = datetime.now(UTC)
        message = (f"from-chat: {name}\n\nFiled by {brought_by} from a conversation with the "
                   f"product role on {now:%Y-%m-%d %H:%M} UTC (conversation "
                   f"{conversation_digest(conversation)}).")
        try:
            return self._checked_write(
                act="file a document", kind="document", text=name, seen=None, against=(),
                found=lambda item: WriteResult(ok=True, existed=True, ref=item.ref),
                write=lambda: file_document(
                    docs_repo=ctx.link.docs_repo, clone_url=self._clone_url(ctx.link.docs_repo),
                    name=name, data=data, message=message, day=f"{now:%Y-%m-%d}",
                    base=getattr(cfg, "docs_branch", "main")),
                saved=_saved_in_the_repository)
        except Exception as exc:  # noqa: BLE001 — nothing was filed, and the person is told
            return _could_not(record_said("document_failed",
                                          language=getattr(self.project, "language", None)),
                              act="file a document", cause=exc)

    def file_cited_documents(self, text: str, *, conversation: str, brought_by: str) -> list:
        """The attachments of `conversation` that `text` names, filed into the product's documents
        and read (`from_chat.file_cited`) — the first yes of a requirement that cites them, which
        is the requester's and authorises it: no admin is asked (S3, owner's decision of
        2026-12-09). Internal by default (`documents/record.py`). One `FiledDocument` each; a file
        that could not be filed carries why. Nothing named, nothing filed."""
        from beeverforge.product import from_chat

        return from_chat.file_cited(self, self.project, text, conversation=conversation,
                                    by=brought_by)

    # ---- the Documents area (#1034) ---------------------------------------

    def _document_write(self, *, path: str, actor: str, act: str, do, uploader: bool = False):
        """The one gate of the Documents area's writes: a product admin's yes (`may_act`) — except
        for the person who has just uploaded the document and chose who reads it (`uploader`) —
        then `do(docs_repo, clone_url, base)` through the product's semaphore."""
        from beeverforge.product.voice import record_said

        if not uploader and not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        cfg = getattr(self.project, "product", None)
        try:
            return self._checked_write(
                act=act, kind="document", text=path, seen=None, against=(),
                found=lambda item: WriteResult(ok=True, existed=True, ref=item.ref),
                write=lambda: do(ctx.link.docs_repo, self._clone_url(ctx.link.docs_repo),
                                 getattr(cfg, "docs_branch", "main")),
                saved=_saved_in_the_repository)
        except Exception as exc:  # noqa: BLE001 — nothing was written, and the person is told
            return _could_not(record_said("document_failed",
                                          language=getattr(self.project, "language", None)),
                              act=act, cause=exc)

    def set_document_audience(self, path: str, audience: str, *, actor: str,
                              uploader: bool = False) -> WriteResult:
        """Change who may read a document: it moves into `shared/` for the client and out of it for
        the product's own people (`documents_view.audience_path`) — the audience is where a
        document sits — in one commit that keeps its history. An admin's; so is the person who
        has just uploaded it (`uploader`) and chose who reads it. `ref` is the new path. The
        document's record is read again at once, and its provenance follows it."""
        from beeverforge.contracts.document import AUDIENCES
        from beeverforge.product import documents_view
        from beeverforge.product.voice import document_said

        if audience not in AUDIENCES:
            return WriteResult(ok=False, refusal=NOT_VALID, detail=document_said(
                "not_an_audience", audience=repr(audience), audiences=" or ".join(AUDIENCES),
                language=getattr(self.project, "language", None)))
        from pathlib import PurePosixPath

        language = getattr(self.project, "language", None)
        if not uploader and not may_act(self.project, actor, via=self._via):
            # the gate comes first: a stranger learns nothing of where a document sits
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        if PurePosixPath(path).parts[:1] == ("conversations",):
            # a conversation's own document: moved out of `conversations/` it stops being withheld
            # as that conversation's (`record.distillate_of`)
            return WriteResult(ok=False, refusal=NOT_VALID, detail=document_said(
                "not_movable", path=path, language=language))
        refusal = documents_view.audience_refusal(path, audience, self._record_of(path))
        if refusal is not None:
            kind, label = refusal
            return WriteResult(ok=False, refusal=NOT_VALID, detail=document_said(
                "not_reachable_folder" if kind == "folder" else "not_reachable_front_matter",
                path=path, audience=audience, label=label, language=language))
        new = documents_view.audience_path(path, audience)
        if new == path:
            return WriteResult(ok=True, existed=True, ref=path)
        message = f"documents: {path} is now read by {audience} ({actor})"

        def do(docs_repo, clone_url, base):
            from beeverforge.product.authoring import move_document

            return move_document(docs_repo=docs_repo, clone_url=clone_url, path=path,
                                 new_path=new, message=message, base=base,
                                 language=getattr(self.project, "language", None),
                                 audience=audience)

        result = self._document_write(path=path, actor=actor, act="change who reads a document",
                                      do=do, uploader=uploader)
        if result.ok and not result.existed:
            self._the_document_moved(path, new, audience)
        return result

    def _record_of(self, path: str):
        """The stored record of the document at `path`, or None when there is none or it cannot be
        read (said in the log: the check then judges by the path alone)."""
        from beeverforge.product.documents.store import Store
        from beeverforge.product.key import product_key

        try:
            store = Store(product_key(self.project))
            line = (store.index().get("paths") or {}).get(path) or {}
            return store.get(path, line["digest"]) if line.get("digest") else None
        except (OSError, ValueError) as exc:
            log.warning("BEEVERFORGE_DOCUMENT_RECORD_UNREAD %s (%s) — its audience is judged by "
                        "its path alone", path, str(exc)[:120])
            return None

    def remove_document(self, path: str, *, actor: str) -> WriteResult:
        """Delete a document from the product's context repository — an admin's. The history stays
        in git; the document leaves the tree, the index and the provenance."""
        message = f"documents: {path} deleted ({actor})"

        def do(docs_repo, clone_url, base):
            from beeverforge.product.authoring import remove_document

            return remove_document(docs_repo=docs_repo, clone_url=clone_url, path=path,
                                   message=message, base=base,
                                   language=getattr(self.project, "language", None))

        result = self._document_write(path=path, actor=actor, act="delete a document", do=do)
        if result.ok and not result.existed:
            self._the_document_moved(path, "")
        return result

    def _the_document_moved(self, old: str, new: str, audience: str = "") -> None:
        """The record of a document that moved or went: its index line follows — with the audience
        it has now — and so does its stored record, which is keyed by path, so the area reads the
        text and the audience at once and not after the next pass. Said in the log when it cannot —
        the repository is right, and the area is wrong until the next pass."""
        from datetime import UTC, datetime

        from beeverforge.product.documents import provenance
        from beeverforge.product.documents.store import Store
        from beeverforge.product.key import product_key

        key = product_key(self.project)
        try:
            store = Store(key)
            line = (store.index().get("paths") or {}).get(old)
            if new and line and audience:
                line = {**line, "audience": audience}
                store.move_record(old, new, str(line.get("digest") or ""), audience=audience)
            elif not new and line and line.get("digest"):
                store.forget_record(old, str(line["digest"]))
            store.update_index({new: line} if new and line else {}, removed=[old],
                               checked_at=datetime.now(UTC).isoformat(timespec="seconds"))
            if new:
                provenance.move(key, old, new)
            else:
                provenance.forget(key, old)
            # THE FILE IT WAS FILED FROM follows it (second review of #1061): sent again, it is
            # answered where the document is now, or filed again once the document was deleted
            from beeverforge.product import attachments

            attachments.follow_filed(key, old, new)
        except Exception as exc:  # noqa: BLE001 — see the docstring
            log.warning("BEEVERFORGE_DOCUMENT_INDEX_NOT_MOVED product=%s %s -> %s (%s) — the "
                        "documents area is wrong until the next pass", key, old, new or "-",
                        str(exc)[:120])

    def answer_the_tech_lead(self, entry: dict, *, by: str):
        """The person's confirmed answer to the Tech Lead's question, given from the needs-action
        conversation it was asked in (#1033): exactly what the sweep does for
        an answer on the card (`asks.apply_answer`), then the Tech Lead's acknowledgement in the
        conversation and the session settled (`action_sessions.give_answer`).

        WHOSE YES IS A CONFIRMATION'S: the person who gave the answer (`confirm._their_own_answer`)
        or a product admin. A write that did not land is `ok=False` and leaves the question
        open."""
        from beeverforge.product import action_sessions

        return action_sessions.give_answer(self.project, self, entry, by=by)

    def accept_manual_verify(self, ref: str, *, by: str) -> WriteResult:
        """A person accepted that a card's criteria are verified by hand: written into the card's
        front matter by the tracker's own edit (`readiness.accept_manual_verify`), ONCE PER CARD —
        a card already accepted is left as it is. The card does not start without it.

        WHOSE YES IS A CONFIRMATION'S: the requester's, on the question the conversation asked them
        for this card (`confirm._confirm_manual_verify`); this writes what they said."""
        from beeverforge.adapters.board_db import now_iso
        from beeverforge.product import readiness
        from beeverforge.product.voice import breakdown_said

        lang = getattr(self.project, "language", None)
        try:
            tracker = self._tracker()
            body = str(tracker.get_ticket(ref).raw or "")
            accepted = readiness.accept_manual_verify(body, by, at=now_iso())
            if accepted != body:
                card_text.write(tracker, ref, body, accepted)
        except Exception as exc:  # noqa: BLE001 — the card keeps waiting for its acceptance
            return _could_not(breakdown_said("not_accepted", ref=ref, language=lang),
                              act=f"accept manual verification on {ref}", cause=exc, ref=str(ref))
        return WriteResult(ok=True, ref=str(ref), existed=accepted == body)

    def prepare_manual_verify(self, number: str, *, actor: str,
                              language: str | None = None) -> tuple[dict | None, str]:
        """What the conversation stages when a person says they accept that a card is verified by
        hand: `(entry, "")` — the `manual_verify` question for their one yes — or `(None, said)`,
        the sentence to say instead, or `(None, "")` when the card waits for no such acceptance
        and the person meant another act. READ-ONLY.

        SEEN ON A DEPLOYMENT: the question was staged only for a card the conversation had just
        written (`confirm._what_waits_after_the_cards`), so a requester who accepted, in the
        conversation, a card written anywhere else was asked again and again, and nothing could
        record it. WHOSE YES: the card's requester's alone (`confirm._their_own_question`, #1085),
        named on the card itself."""
        from beeverforge.product import readiness
        from beeverforge.product.voice import manual_verify_already, manual_verify_not_theirs

        number = canonical_ref(number)
        lang = language or getattr(self.project, "language", None)
        try:
            card = self._tracker().get_ticket(number)
        except Exception as exc:  # noqa: BLE001 — not read is never "not held"; another act may be
            log.info("BEEVERFORGE_MANUAL_VERIFY_UNREAD project=%s card=%s — the card could not be "
                     "read (%s)", self.project.name, number, str(exc)[:160])
            return None, ""
        if not (card.manual_verify or any(readiness._is_manual(c.verified_by)
                                          for c in card.acceptance_criteria)):
            return None, ""
        if card.manual_verify_accepted_by:
            return None, manual_verify_already(ref=number, language=lang)
        requester = str(card.requester or "").strip()
        if not requester or requester != str(actor or "").strip():
            return None, manual_verify_not_theirs(ref=number, language=lang)
        entry = {"kind": "manual_verify", "card": number,
                 "criteria": [c for c in readiness._manual(card) if c != "the card"],
                 "requester": requester}
        return entry, ""

    # ---- an import (#993) ---------------------------------------------------------------------

    def _may_import(self, brought) -> WriteResult | None:
        """Why `brought` may not be planned or landed here — or None. The corpus must be seen, the
        person must be one whose yes writes (`may_act`), and the folder's requirements must not
        contradict themselves."""
        from beeverforge.product.voice import import_said

        ctx = self.context()
        if not ctx.available or not ctx.docs_path:
            return self._cannot_see_the_product()
        if brought.refusals:
            return WriteResult(ok=False, refusal=NOT_VALID, detail=import_said(
                "contradicts_itself", language=getattr(self.project, "language", None),
                errors="; ".join(brought.refusals[:3])))
        return None

    def plan_import(self, brought, *, actor: str, origin: str = ""):
        """What importing `brought` WOULD do to this product, read against its checkout as it is
        now — nothing is written (#993). An `importing.Imported` with the plan, or the refusal.

        GATED LIKE THE WRITE. A plan names the product's requirements and the folder's files, and
        only a person whose yes would land it is shown one."""
        from beeverforge.product import importing
        from beeverforge.product.authoring import _requirement_branches, _w
        from beeverforge.product.voice import import_said

        lang = getattr(self.project, "language", None)
        if not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, refusal=NOT_YOURS,
                               detail=unauthorized_message(self.project))
        bad = self._may_import(brought)
        if bad is not None:
            return bad
        ctx = self.context()
        origin = origin or brought.manifest.get("origin") or brought.name
        try:
            branches = _requirement_branches(self._forge(), ctx.link.docs_repo)
            if branches is None:
                return WriteResult(ok=False, refusal=NOT_REFUSED,
                                   detail=_w(lang, "branches_unreadable"))
            from beeverforge.product.requirement_acceptance import product_of

            root = Path(ctx.docs_path)
            ident = importing.import_id(brought, _today())
            if importing.record_of(root, ident) is not None:
                return importing.Imported(ok=True, existed=True, detail=import_said(
                    "already", language=lang, origin=origin, id=ident))
            the_plan = importing.plan(
                brought, root=root, requirements_dir=ctx.requirements_dir,
                first=importing.first_number(root, ctx.requirements_dir, branches,
                                             self.next_requirement_number()),
                ident=ident, origin=origin, existing_terms=ctx.domain,
                product=product_of(ctx.link.docs_repo))
        except Exception as exc:  # noqa: BLE001 — a plan that cannot be made writes nothing
            return _could_not(import_said("failed", language=lang, origin=origin),
                              act="plan an import", cause=exc)
        if not the_plan.lands_anything:
            return importing.Imported(ok=True, existed=True, plan=the_plan, detail=import_said(
                "nothing_new", language=lang, origin=origin))
        return importing.Imported(ok=True, plan=the_plan,
                                  detail=importing.said(the_plan, landed=False, language=lang))

    def import_requirements(self, brought, *, actor: str, origin: str = "", token: str = ""):
        """Land `brought` in the product — planned again against the base as it is under the
        product's semaphore, ONE commit, ONE push (#993) — then refresh the product's knowledge so
        the next search finds what arrived.

        `token` is the plan the person said yes to (`Plan.token`): a product that moved since is
        planned again and NOTHING is written — the new plan comes back for a new yes. Every
        requirement it lands is noted as saved in the product's write sequence, so a conversation
        drafting the same title at this moment is told it was just written."""
        from beeverforge.product import importing
        from beeverforge.product.voice import import_said

        lang = getattr(self.project, "language", None)
        if not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, refusal=NOT_YOURS,
                               detail=unauthorized_message(self.project))
        bad = self._may_import(brought)
        if bad is not None:
            return bad
        ctx = self.context()
        cfg = getattr(self.project, "product", None)
        origin = origin or brought.manifest.get("origin") or brought.name

        try:
            result = self._corpus_changed(self._checked_write(
                act="import requirements", kind="import", text=f"import {brought.digest[:10]}",
                seen=None, against=(), saved=_saved_in_the_repository,
                found=lambda item: WriteResult(ok=True, existed=True, ref=item.ref),
                write=lambda: _imported_and_noted(
                    self.project, docs_repo=ctx.link.docs_repo,
                    clone_url=self._clone_url(ctx.link.docs_repo), brought=brought,
                    forge=self._forge(), requirements_dir=ctx.requirements_dir,
                    base=getattr(cfg, "docs_branch", "main"), by=actor, origin=origin,
                    agreed=importing.Agreed(token=token, floor=self.next_requirement_number()),
                    language=lang)))
        except Exception as exc:  # noqa: BLE001 — nothing landed, and the person is told
            return _could_not(import_said("failed", language=lang, origin=origin),
                              act="import requirements", cause=exc)
        if result.ok and not result.existed:
            self._refresh_after_import(list(getattr(result, "landed", []) or []))
        record = getattr(result, "record", None) or {}
        if result.ok and record:
            # TOLD ONCE, TO THE ROOM (#994): what arrived, from where, and how many — after the
            # knowledge is brought up to it, so a question asked on hearing it finds what arrived.
            # TOLD FROM THE RECORD, AND TOLD AGAIN WHEN IT NEVER WAS (review of PR #1000): the
            # commit lands before the telling, and a crash between the two left an import nobody
            # was told of — a retry of the same import finds its record on the base (`existed`),
            # and tells it from that. Whether it was told is the events' own ledger's to say
            # (`events._once`, by the import's id): told once, never twice, never lost.
            from beeverforge.product import events

            events.imported(self.project, ident=str(record.get("id") or ""),
                            origin=str(record.get("origin") or ""),
                            counts=dict(record.get("counts") or {}))
        return result

    def import_under_review(self):
        """The newest import into this product, as the product stands now (#994): an
        `importing.Review` — where its requirements came from, how many are still proposed, the
        order its record suggests, where the design is and what is still open — or None when
        nothing was ever imported. Read from the checkout's record and the corpus, never stored:
        the corpus moving is what closes what was open."""
        from beeverforge.product import importing

        ctx = self.context()
        if not ctx.docs_path:
            return None
        record = importing.newest(Path(ctx.docs_path))
        if record is None:
            return None
        return importing.review(record, ctx.corpus if ctx.available else None,
                                decisions=_decisions_in_documents(self.project))

    def _refresh_after_import(self, landed: list[str]) -> None:
        """THE PRODUCT'S KNOWLEDGE, BROUGHT UP TO WHAT LANDED — the documents read into the
        product's memory and its index brought up to the new corpus, so the next search finds
        them (#993). Outside the semaphore, always: reading a document may ask a model.

        Told as ONE event by the import itself, never a message per file: the pass is handed an
        announcement that tells nobody. Best-effort — the scheduled pass reads whatever this did
        not reach, and the turn's own sync brings the index up before it searches."""
        from beeverforge.product.documents.ingest import ingest
        from beeverforge.product.importing import INGEST_SECONDS
        from beeverforge.product.index import retrieval

        try:
            ctx = self.context()
            if not ctx.docs_path:
                return
            documents = documents_of_an_import(landed)
            if documents:
                ingest(self.project, root=Path(ctx.docs_path), commit=ctx.docs_commit,
                       paths=documents, terms=[f.term for f in ctx.domain.live()],
                       announce=_one_event_for_the_import, budget_seconds=INGEST_SECONDS)
            if retrieval.enabled():
                retrieval.refresh(self.project, corpus=ctx.corpus,
                                  requirements_dir=ctx.requirements_dir)
        except Exception:  # noqa: BLE001 — what landed stands; the next pass reads it
            log.warning("[%s] the product's knowledge was not refreshed after an import",
                        getattr(self.project, "name", "?"), exc_info=True)

    def baseline(self, *, areas: list[str] | None = None) -> WriteResult:
        """The brownfield first pass: READ the source repository, write what it appears to do.

        Reverse engineering, with the one rule that makes it safe (brownfield.py): the output is
        OBSERVATIONS, never requirements. A requirement says what MUST be true; code says what IS
        true, bugs included. Turning the second into the first freezes bugs into promises the
        factory would then defend, and the provenance would be a lie — "asked by: the code" is
        not a person. So everything lands as `observed`, in ONE pull request, and a human turning
        an entry into `accepted` is the only event that creates a promise.

        Reads the CODE repo, writes to the DOCS repo — the two are different by design (ADR-0019)
        and this method is the only place they meet."""
        from beeverforge.product.authoring import propose_baseline
        from beeverforge.product.brownfield import milestone_files
        from beeverforge.product.voice import record_said

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()

        sandbox, workspace = self._source_workspace()
        if workspace is None:
            return WriteResult(ok=False, detail=record_said("no_code_copy", language=lang),
                               refusal=NOT_REFUSED)

        answer = self._role().survey(sandbox=sandbox, workspace=workspace,
                                     areas=areas or [], layout=self._layout_hint(workspace))
        if not answer.ok or answer.baseline is None:
            return _could_not(record_said("unsurveyed", language=lang),
                              act="survey the product", cause=answer.error)

        baseline = answer.baseline
        from datetime import UTC, datetime

        files = milestone_files(
            baseline, product=self.project.name,
            first_number=self.next_requirement_number(),
            requirements_dir=ctx.requirements_dir,
            date=datetime.now(UTC).date().isoformat())
        try:
            return propose_baseline(
                docs_repo=ctx.link.docs_repo,
                token=self.token or "",   # `gh` has no ambient login in the worker
                forge_kind=self._forge_kind(),
                # "was this baseline already proposed?", through the port — the duplicate this
                # prevents is forty candidate requirements proposed twice
                forge=self._forge(),
                clone_url=self._clone_url(ctx.link.docs_repo),
                files=files, product=self.project.name,
                observations=len(baseline.observations), covered=baseline.covered,
                base=getattr(self.project.product, "docs_branch", "main"),
                language=recorded(self.project))
        except Exception as exc:  # noqa: BLE001 — a chat listener must not see a traceback
            return _could_not(record_said("survey_failed", language=lang),
                              act="write the baseline", cause=exc)

    def _source_workspace(self):
        """A checkout of the SOURCE repository — what the survey reads.

        Every other operation here works on the DOCS checkout; this is the one that needs the
        code. Separate method so the difference is impossible to miss at a call site."""
        from beeverforge.adapters.sandbox.base import Workspace
        from beeverforge.adapters.sandbox.registry import judging_worktree
        from beeverforge.runtime.repo_cache import RepoCache

        repo = self._source_repo()
        if not repo:
            return None, None
        try:
            url = self._clone_url(repo)
        except Exception as exc:  # noqa: BLE001 — `baseline()` calls this outside a try
            # `_clone_url` raises on a forge this deployment does not implement, which is the
            # honest error `build_forge` promises. It must not become a traceback in a chat
            # listener: the caller already answers "não consegui obter uma cópia do código".
            log.warning("product: cannot address the source repository of %s (%s) — the baseline "
                        "has nothing to read", getattr(self.project, "name", "?"), exc)
            return None, None
        from beeverforge.loader import load_manifest_base_branch
        from beeverforge.runtime.repo_cache import current_branch

        path = RepoCache().sync(f"{self.project.name}-source", url,
                                load_manifest_base_branch(self.project, default=""))
        if path is None:
            return None, None
        from beeverforge.product.sources import declared_elsewhere

        declared = declared_elsewhere(self.project, path)
        if declared:
            path = RepoCache().sync(f"{self.project.name}-source--base", url, declared)
            if path is None:
                log.warning("product: the base branch %s the manifest of %s declares could not be "
                            "checked out — the baseline has nothing to read", declared,
                            self.project.name)
                return None, None
        # THE WORKSPACE IS TOLD WHAT THE CHECKOUT ACTUALLY IS, not what this line hoped. Both
        # fields said `main` regardless, so on a `master` client every judgement the baseline
        # produced described its branch by a name that does not exist there.
        landed = current_branch(path) or "main"
        return judging_worktree(self.project, root=path), Workspace(path=str(path), branch=landed,
                                                                    base_branch=landed)

    @staticmethod
    def _layout_hint(workspace) -> str:
        """The top-level shape of the repo, so the survey starts from what exists rather than
        guessing directory names. Cheap: one listing, no reads."""
        from pathlib import Path as _P

        try:
            entries = sorted(p.name for p in _P(workspace.path).iterdir()
                             if not p.name.startswith("."))[:40]
            return "## Repository layout\n" + "\n".join(f"- {e}" for e in entries)
        except OSError:
            return ""

    def _open_delivery(self, requirement, results: list[WriteResult], *, by: str = "",
                       tracker=None, conversation: str = "", requester: str = "") -> None:
        """The moment a requirement becomes filed work is the moment she starts WAITING on it
        (ADR-0021): a `delivery` loop opens here, and it closes when every one of these issues is
        delivered — each card's delivery through its door announces what it completes
        (`lifecycle.loops.announce_what_it_completes`, #414) — and only then does she say "está
        pronto", in the conversation it was asked in (`conversation`), else the room (#267 slice
        3).

        THROUGH EACH CARD'S DOOR (ADR-0055, amended 2026-10-04, #414). The promise spans several
        cards, and the breakdown REUSED some of them — open cards the requirement verified on the
        board, which no transition of theirs marked as joining it — so it opened here, beside every
        door, and an all-reused requirement went through none. Now every card of the breakdown,
        filed or reused, is handed `promised`, carrying the whole promise (`_track_requirement`):
        recorded on each card, and opened by the door's `Loops("open")` with the first card it
        admits — ONE per subject, so every other card finds it owed already. A card the door
        refuses (closed or removed since the breakdown read it) records nothing and stops nobody:
        the others open the same promise this opened before, over every card that landed. Keyed by
        the card and the promise (`_promised_id`), so a retried breakdown is answered from each
        card's record and opens nothing twice.

        Filing is the ONLY place this can open. Its first builder, `followup.deliveries_to_open`
        (gone since #414), existed, was tested, and was called by nothing — the twelfth instance
        of this repo's signature defect, caught the same hour it was written. Closing worked;
        nothing ever opened, so "it's done" was a sentence she could still never say.
        Best-effort: the issues were filed either way, and a delivery she fails to track is a
        missing courtesy, not lost work — but it says so.

        EVERY CARD IT BECAME, AS THE TRACKER NAMED IT (#485). The loop was keyed on the refs that
        are numbers, so on Jira (`CONT-412`) it never opened, and a card filed in another
        repository of the product (`owner/web#3`) was dropped from it — the delivery then closed
        when the cards it kept shipped, with that one still open. The promise is keyed on the refs
        themselves (`refs.canonical_refs`), in the spelling its readers compare."""
        import logging

        log = logging.getLogger("beeverforge.product")
        try:
            from beeverforge.contracts.refs import canonical_ref, canonical_refs

            landed = [r.ref for r in results if r.ok and r.ref]
            # EVERY CARD, IN THE ONE SPELLING THE LEDGER COMPARES (#485), the first ref that
            # carries it — and the card's door is handed the ref it was filed under
            refs: dict[str, str] = {}
            for ref in landed:
                refs.setdefault(canonical_ref(ref), str(ref))
            cards = canonical_refs(landed)
            if not cards:
                return  # nothing was filed, so nothing is owed
            from beeverforge.lifecycle import CardEvent, transition
            from beeverforge.lifecycle.ports import Ports

            owed = self._track_requirement(requirement.number, cards,
                                           conversation=conversation, requester=requester,
                                           **_filed_as(self, requirement))
            # THE BOARD IS NOT READ (`columns={}`): a promise moves nothing, and whether a card may
            # join one is the tracker's word on whether it is open — so a board that cannot be
            # read does not cost a promise this opened before without it
            ports = Ports(self.project, tracker=tracker, columns={})
        except Exception as exc:  # noqa: BLE001 — the work was filed; only the follow-up is lost
            log.warning("could not start tracking the delivery of REQ-%s (%s) — the work exists, "
                        "but nobody will announce when it is done",
                        getattr(requirement, "number", "?"), exc)
            return
        name = getattr(self.project, "name", "") or ""
        # WHETHER ANY CARD CARRIES THE PROMISE is known only once every door was asked (review of
        # #524): a door that raises says so for its card, and only when NO card carries it, and
        # one did raise, is the promise said lost — once, as before #414. A promise every door
        # refused is left unsaid: its cards are gone, so it would never close
        carried, unrecorded = False, []
        for card in cards:
            ref = refs[card]
            try:
                moved = transition(self.project, ref, CardEvent.PROMISED,
                                   by=str(by or "") or "the product role",
                                   facts={"requirement": requirement.number, "owed": owed},
                                   event_id=_promised_id(name, ref, owed), ports=ports)
            except Exception as exc:  # noqa: BLE001 — one card must not cost the others' promise
                log.warning("BEEVERFORGE_PRODUCT_PROMISE_UNRECORDED ref=%s req=%s (%s) — the "
                            "card's door could not be gone through", ref, requirement.number, exc)
                unrecorded.append(str(ref))
                continue
            if moved.refused:
                log.info("REQ-%s: #%s was not promised — %s", requirement.number,
                         str(ref).lstrip("#"), moved.refused)
                continue
            carried = True
            if moved.failed:
                log.warning("BEEVERFORGE_PRODUCT_PROMISE_NOT_OPENED ref=%s req=%s (%s) — the "
                            "hourly round opens it again", ref, requirement.number,
                            "; ".join(moved.failed))
        if unrecorded and not carried:
            log.warning("could not start tracking the delivery of REQ-%s: no card of it recorded "
                        "its promise (%s) — the work exists, but nobody will announce when it is "
                        "done", requirement.number, ", ".join(unrecorded))

    def _reused_card(self, draft, requirement, tracker,
                     known_open: set[str] | None) -> str | None:
        """The open card this front already lives on — VERIFIED — or None to file it normally.

        The verification is the whole point. `already_on_board` is a model's claim about a board,
        and honouring it unchecked would let one hallucinated number delete a front of work with
        nothing anywhere saying so. So an unconfirmable claim files the issue: a duplicate is
        visible on the board and a person can close it in one click, while work dropped on a claim
        nobody checked is invisible for ever and nobody ever learns it was owed. When the two
        failures are not symmetric, the guard must not be either.
        """
        claimed = draft.already_on_board
        if not claimed:
            return None
        if known_open is None:
            log.warning("BEEVERFORGE_PRODUCT_REUSE_UNVERIFIED ref=#%s — the breakdown says this "
                        "front is "
                        "already carded, but the board could not be read, so the claim cannot be "
                        "checked. Filing it: a duplicate beats work silently dropped.", claimed)
            return None
        if claimed not in known_open:
            log.warning("BEEVERFORGE_PRODUCT_REUSE_UNKNOWN ref=#%s — the breakdown named a card "
                        "that is "
                        "not open on the board we just read. Filing “%s” instead of trusting it.",
                        claimed, draft.title.strip()[:60])
            return None
        # A CARD THAT ALREADY EXECUTES THIS REQUIREMENT SAYS SO in its own `## Source` (#563 slice
        # 18d): nothing is noted on it, and a closed one is not woken by a comment. By its FILE too
        # (#490): a card filed from a removed requirement under this number executes another text,
        # and is told it serves this one, as any other requirement's card is
        if claimed in {canonical_ref(t.number) for t in _executing(
                getattr(self, "_board_tickets", None) or [], requirement.number,
                path=getattr(requirement, "path", ""))}:
            return claimed
        # The reuse is only half of it: a card serving a requirement that does not SAY so has the
        # same problem the duplicate had — the link exists in one chat message and nowhere a person
        # will ever look. Best-effort on purpose (the tracker contract in adapters/tracker/base.py:
        # best-effort is the caller's decision), because a refused comment must not turn a correct
        # reuse into a duplicate.
        try:
            from beeverforge.product.voice import _pick

            tracker.comment(
                f"#{claimed}",
                # THE RECORD'S LANGUAGE: a note on the team's card, whoever is spoken to meanwhile
                _pick(_ALSO_SERVES, recorded(self.project)).format(
                    number=f"REQ-{requirement.number:04d}", title=requirement.title))
        except Exception as exc:  # noqa: BLE001
            log.info("BEEVERFORGE_PRODUCT_REUSE_UNANNOTATED ref=#%s req=%s (%s) — the card is "
                     "reused and "
                     "the citation is only in this line", claimed, requirement.number, exc)
        return claimed

    def _vetter(self, requirement, tracker, *, gates=None, board=None, author: str = "",
                fronts: Callable | None = None):
        """The check every card of this requirement passes before it is filed (#392): the floor
        and the judge of `cards.vet_issue`, over the body `_issue_body` renders, with one redraft
        on the AUTHOR's engine in a room with nothing to open — the tech-lead's for the cards it
        writes (`author="techlead"`), the product role's otherwise.

        `gates` and `board` are what readiness check (c) and the undeclared-reference check need
        at writing time (S1, wired in S3): the project's blocking checks as `name: command`, and
        the cards the board holds by their tracker state. None — not read — says nothing on them.
        `fronts(draft)` is the breakdown as `draft`'s writer is shown it (`cards.Front`).
        THE JUDGE IS NOT THE AUTHOR'S: `_card_judge` builds it on the reviewer's axis."""
        from beeverforge.product import cards
        from beeverforge.runtime import product_material

        ctx = self.context()
        harness = self._techlead_harness() if author == cards.AUTHOR_TECHLEAD else self._agent
        if harness is None:
            from beeverforge.adapters.agent import build_product

            harness = build_product(self.project)
        judge = self._card_judge(harness)
        rubric = cards.load_rubric(ctx.docs_path)
        redraft = cards.as_json(cards.in_a_room(self.project, harness, cards.DRAFT_PHASE))
        source = (f"REQ-{requirement.number:04d} — {requirement.title}\n\n"
                  f"{getattr(requirement, 'body', '') or ''}")
        # WHAT THE PRODUCT'S DOCUMENTS HOLD IS IN THE BUILDER'S REACH (builder-has-the-product): the
        # builder is lent this context repository read only, so a card may cite what lives there
        product = (product_material.reach_in(Path(ctx.docs_path)) if ctx.docs_path
                   else None)
        records = _records_home(self)
        from beeverforge.runtime import builders_reach

        # WHAT THE BUILDER WILL HAVE, READ ONCE PER REPOSITORY FOR THE WHOLE BREAKDOWN (`Writing`):
        # the code at the head of its base too, so a criterion that needs a file nowhere is refused
        # here. The role writes paths as its view reads them (`src/<name>/…`), so each is looked up
        # in the repository's own terms too (`builders_reach.in_terms_of`)
        writing = builders_reach.Writing(self.project, docs=ctx.docs_path or None)

        def reach_of(draft):
            home = self._home_of(draft)
            return builders_reach.in_terms_of(
                writing.reach(home), lambda path: self._in_repository_terms(path, home))

        def vet(draft):
            fields = draft.model_dump()
            kept, why = cards.vet_issue(
                fields, source=source, rubric=rubric, judge=judge, redraft=redraft,
                body_of=lambda f: self._issue_body(draft.model_copy(update=f), requirement,
                                                   tracker),
                project_name=getattr(self.project, "name", "") or "",
                language=getattr(self.project, "language", None), gates=gates, board=board,
                product_reach=product,
                # THE REQUIREMENT'S TEXT, what a card's `requirement:` references resolve in
                requirement=getattr(requirement, "body", None), records=records,
                fronts=fronts(draft) if fronts is not None else None,
                reach=reach_of(draft))
            return (None if kept is None else draft.model_copy(update=kept)), why

        return vet

    def _card_judge(self, harness):
        """The card judge: on the reviewer's axis (`cards.build_judge`) — or, for a module HANDED
        a harness, only the judge handed with it (`card_judge=`, None when none was), so a module
        built with a double never reaches a live model through a door its maker did not hand it,
        and a double that answers every prompt alike is never read as a judge that could not be
        read (which, for a requirement's cards, files nothing — review of #390)."""
        from beeverforge.product import cards

        if self._agent is not None:
            if self._handed_card_judge is None:
                log.info("[%s] the card loop runs on the floor only: this module was handed a "
                         "harness and no card judge", getattr(self.project, "name", "?"))
            return self._handed_card_judge
        return cards.build_judge(self.project)

    def _issue_body(self, draft, requirement, tracker, *, belongs_to: str = "",
                    runs_there: bool = False, waiting_on: str = "",
                    depends_on: tuple[str, ...] = (), waits_by: str = "") -> str:
        return issue_body(draft, requirement_path=self._requirement_path(requirement),
                          belongs_to=belongs_to, runs_there=runs_there, depends_on=depends_on,
                          waits_by=waits_by,
                          waits_at=_now_utc() if waits_by else "",
                          docs_repo=self.context().link.docs_repo,
                          docs_url=self._docs_url(),
                          commit=self.context().docs_commit,
                          awaiting=awaiting_of(requirement),
                          # THE ONE HOP nothing made: a card born from a requirement is asked
                          # for by whoever asked for the requirement
                          requester=getattr(requirement, "asked_by", "") or "",
                          requester_forge=forge_identity_for(
                              getattr(self, "project", None),
                              getattr(requirement, "asked_by", "") or "", tracker)
                          ) + waiting_section(waiting_on)

    def _file_one(self, draft, requirement, tracker, board,
                  *, known_open: set[str] | None = None, vet=None,
                  filing: _Filing = _ALONE) -> WriteResult | None:
        """One front filed, or why it was not — None when the review passed a draft that waits for
        other cards than `draft` did (`_Filing.written_again`), and its turn is read again."""
        from beeverforge.product import new_text
        from beeverforge.product.voice import breakdown_said

        lang = getattr(self.project, "language", None)
        reused = self._reused_card(draft, requirement, tracker, known_open)
        if (reused and filing.fence is not None
                and canonical_ref(reused) in filing.fence.rewritten):
            # TWO FRONTS NAMED ONE CARD OF AN EARLIER TEXT: it was written again for the first, and
            # carries nothing of this one
            reused = None
        # A CARD OF AN EARLIER TEXT IS WRITTEN AGAIN, over itself, from this front
        if reused and canonical_ref(reused) not in filing.earlier:
            self._place_a_card_never_placed(f"#{reused}", tracker=tracker, board=board,
                                            by=filing.by, on_board=filing.on_board,
                                            requirement=requirement)
            return WriteResult(ok=True, ref=f"#{reused}", existed=True,
                               detail=breakdown_said("already_carried", ref=reused,
                                                     language=lang))
        # A DELIVERABLE THAT BELONGS WITH THE REQUIREMENTS IS NOT A CARD FOR THE BUILDER (S3,
        # #1021): no ticket is created. The product role is handed the text to record through
        # `propose`, confirmed by the person (`confirm._confirm_draft`). Nothing is checked or
        # judged here: no card is written, and the document has its own confirmation.
        from beeverforge.product import readiness

        kind = readiness.deliverable_of(draft)
        if kind in readiness.NOT_FOR_THE_BUILDER:
            log.info("BEEVERFORGE_PRODUCT_FRONT_ROUTED_TO_PRODUCT project=%s req=%s kind=%s — the "
                     "deliverable is not for the builder; no card was created",
                     getattr(self.project, "name", "?"), getattr(requirement, "number", "?"), kind)
            return WriteResult(ok=True, routed={
                "kind": kind, "title": draft.title.strip(), "objective": draft.objective.strip(),
                "criteria": [str(c) for c in draft.acceptance_criteria]})
        # EVERY CARD OF A REQUIREMENT IS CHECKED BEFORE THE BOARD SEES IT (#392) — the floor and
        # the judge a requested card and a defect already pass; one the judge still blocks after a
        # redraft is not filed, and the breakdown says which front and why
        if vet is not None and not filing.vetted:
            vetted, why = vet(draft)
            if vetted is None:
                return _not_vetted(self.project, draft, why, lang, requirement=requirement,
                                   filing=filing)
            if filing.written_again is not None and (
                    vetted.builds_on != draft.builds_on or vetted.depends_on != draft.depends_on):
                filing.written_again(vetted)
                return None
            draft = vetted
        where, elsewhere = self._filing_repo(draft, tracker)
        # IN THE TERMS OF THE REPOSITORY IT IS FILED IN (journey 0, #640): the role wrote its
        # paths as its view reads them, `src/<name>/…`, and the repository reads them from its root
        draft = _in_repository_terms(self, draft, where)
        title = draft.title.strip()
        # A FRONT FILED WHERE ITS REF DOES NOT SAY ITS REPOSITORY SAYS IT ON THE CARD (#665): on a
        # board that keeps every card in one place, so the queue, the pickup and the pre-flight
        # never run it in this project's repository; and on the platform's own board, which keeps
        # the repository beside the card's number and whose card a person reads (#1288)
        from beeverforge.adapters.tracker.registry import holds_the_repository

        beside = bool(where) and holds_the_repository(self.project)
        # A FRONT FILED WAITING ON ONE NOT FILED SAYS SO ON ITS CARD (#487): `filing.waiting_on`
        # is the whole title of the front not filed that the breakdown found this one waits on
        body = self._issue_body(draft, requirement, tracker, waiting_on=filing.waiting_on,
                                depends_on=filing.depends_on, waits_by=filing.waits_by,
                                belongs_to=(self._home_of(draft) if beside or not where
                                            else ""), runs_there=beside)

        def _write() -> WriteResult:
            # THE RE-READ AND THE WRITE, UNDER THE PRODUCT'S SEMAPHORE (#563 slice 18d, ADR-0051
            # D7/D8): a card of this requirement filed since the breakdown began holds this front,
            # and nothing here asks a model — the vet above ran before the lock was taken
            held = filing.fence.before(draft) if filing.fence is not None else None
            if held is not None:
                return held
            # An existing issue with this title is this operation's own prior result far more often
            # than it is a coincidence: a retried conversation must not file the work twice.
            existing = tracker.find_ticket(title=title) or self._titled_in(where, title)
            if _takes(tracker.find_ticket, "repo"):
                # …IN THE REPOSITORY IT IS FILED FOR, on a tracker that tells two cards of one title
                # in two repositories apart
                existing = tracker.find_ticket(title=title, repo=where)
            existing = ref_label(reused) if reused else existing
            if existing and canonical_ref(existing) in filing.earlier:
                again = new_text.write_again(self, tracker, str(existing), title=title, body=body,
                                             number=requirement.number)
                if again is not None:
                    return again
            if existing:
                return WriteResult(ok=True, ref=str(existing), existed=True,
                                   detail=breakdown_said("title_exists", language=lang))
            return WriteResult(ok=True, ref=str(tracker.create_ticket(
                title=title, body=body, **({"repo": where} if where else {}))))

        try:
            written = self._checked_write(
                act=f"file work: {title[:60]}", kind="ticket", text=title, seen=None,
                write=_write, saved=_saved_on_the_board, against=_CARD_KINDS,
                found=_the_card_just_asked_for)
        except Exception as exc:  # noqa: BLE001 — one bad issue must not lose the others
            return _because(_could_not(breakdown_said("file_failed", title=title, language=lang),
                                       act=f"file work: {title[:60]}", cause=exc),
                            breakdown_said("because_unrecorded", language=lang))
        if written.ok and written.existed and not written.just_asked:
            self._place_a_card_never_placed(written.ref, tracker=tracker, board=board,
                                            by=filing.by, on_board=filing.on_board,
                                            requirement=requirement)
        if not written.ok or written.existed:
            return written
        ref = written.ref
        from beeverforge import requester_record

        asked = requester_identity(getattr(requirement, "asked_by", "") or "")
        requester_record.record_opened(getattr(self, "project", None), ref,
                                       requester=asked or filing.requester or filing.by,
                                       conversation=filing.conversation,
                                       via="" if asked else getattr(self, "_via", ""))
        # THE CRITERIA A PERSON VERIFIES, said on the result so the conversation can ask the
        # requester once (S3, readiness's `manual-verify`): never a card started without it
        from beeverforge.product.readiness import manual_criteria

        verified_by_a_person = manual_criteria(draft.acceptance_criteria, draft.proves_with)
        if written.rewritten:
            # IT STAYS WHERE IT IS ON THE BOARD: a card that was there is not filed again
            return replace(written, manual_verify=verified_by_a_person)

        if board is not None:
            # A PLACEMENT THAT RAISED AND ONE THAT ANSWERED `False` ARE ONE STATE — a card with no
            # column, invisible to `readiness`/`propose_queue` for ever, while the reply says it is
            # in the Backlog. `file_defect` already reports them through a single flag; the branch
            # here was written twice and the raising half answered in English with the exception
            # inside it. One state, one sentence, one place to change it.
            from beeverforge.contracts.refs import split_repo_ref

            # a card filed in another repository of the product comes back QUALIFIED (C-18); the
            # card's ref is the part after the repository — a number on GitHub and a key on Jira,
            # which the port takes since C-05 (#479)
            key = split_repo_ref(ref)[1]
            if not key:
                # NO REF, NO CARD TO MOVE — but the tracker said it filed one, so this reports the
                # same way a board refusal does rather than raising over a courtesy
                log.warning("BEEVERFORGE_PRODUCT_CARD_NOT_PLACED ref=%r reason=no-ref — the "
                            "tracker answered no ref for the card it filed", ref)
                return WriteResult(ok=True, ref=str(ref),
                                   detail=breakdown_said("unplaced_no_ref", language=lang),
                                   manual_verify=verified_by_a_person)
        placed, column, retried = self._filed_through_the_door(
            str(ref), by=filing.by, tracker=tracker, board=board, just_filed=True)
        if board is not None and not placed:
            log.warning("BEEVERFORGE_PRODUCT_CARD_NOT_PLACED ref=%s column=%s — the card exists "
                        "but has no column, so the queue cannot see it until a person places it",
                        ref, column)
            return WriteResult(ok=True, ref=str(ref),
                               detail=breakdown_said(
                                   "unplaced" if retried else "unplaced_by_hand", language=lang),
                               manual_verify=verified_by_a_person)
        return WriteResult(ok=True, ref=str(ref), detail=elsewhere,
                           manual_verify=verified_by_a_person)

    def _place_a_card_never_placed(self, ref: str, *, tracker, board, by: str = "",
                                   on_board: dict | None = None, requirement=None) -> None:
        """A CARD A BREAKDOWN FOUND, AND THAT NO DOOR EVER PLACED: placed now.

        THE WINDOW THIS CLOSES. A round of the breakdown is run again when its worker went away
        (`ProductBreakdownWorkflow`). The card is written first and placed in its column after, and
        a worker that died between the two left a card in the tracker that the run again found by
        its title, called `existed`, and went past — with no column and no record, so nothing
        placed it afterwards: `_filed_through_the_door`'s repair is of a RECORDED transition, and
        this one never was.

        ONLY A CARD WITH NO RECORD AT ALL. A card that has any transition went through its door,
        and a person may have moved it since; filing it again would pull it back to the backlog.

        AND ONLY ONE THE BREAKDOWN'S OWN READ SHOWS IN NO COLUMN, or one that read does not hold
        and is demonstrably this breakdown's. No record is not proof that nobody placed it: a card
        a person wrote or moved by hand has none either, and neither has one another tool wrote.
        The column comes from the board read the breakdown made once (`on_board`, looked up as the
        rest of the code looks a ref up: `refs.board_key`), never from another read per card.

        A CARD THE READ DOES NOT HOLD is not "in no column", and it is not always somebody else's:
        a read lists the tracker's cards and overlays the board's columns, so a card written and
        never added to a board that needs `add_item` still comes back with no column on the
        trackers that list every issue (GitHub, a local board), but a read that is scoped (an epic
        below which a card is listed, a query's slice) or capped leaves it out — and that is
        exactly the card a worker that died after the write leaves. So membership of the read does
        not tell the factory's card from a person's; PROVENANCE does. The card is read once, and is
        placed only when it is in the tracker's own repository, is open, and says in its own body
        that this role's breakdown of THIS requirement wrote it (`filed_by_the_product_role`, and
        the requirement its `## Source` cites, from the same file). Any other card the read lacks
        (another repository's, a person's, another tool's, another requirement's, a closed one) is
        left alone.

        A record or a board that cannot be read says nothing, and nothing is done: unread is not
        empty. NEVER RAISES — the card is found either way, and the log says why not placed."""
        if board is None or not ref:
            return
        try:
            self._place_a_found_card(ref, tracker=tracker, board=board, by=by,
                                     on_board=on_board, requirement=requirement)
        except Exception:  # noqa: BLE001 — a courtesy to a card already found: never lose the round
            log.warning("BEEVERFORGE_PRODUCT_FOUND_CARD_NOT_CHECKED ref=%s — a card the breakdown "
                        "found could not be checked for a placement; it is left as it is", ref,
                        exc_info=True)

    def _place_a_found_card(self, ref: str, *, tracker, board, by: str, on_board: dict | None,
                            requirement) -> None:
        """The body of `_place_a_card_never_placed`, which owns what it does when this raises."""
        from beeverforge.contracts.refs import canonical_ref
        from beeverforge.lifecycle import record

        name = getattr(getattr(self, "project", None), "name", "") or ""
        try:
            never_placed = not record.read(record.keyed_sink(), name, canonical_ref(ref)).rows
        except Exception:  # noqa: BLE001 — unread is not empty: leave the card as it is
            log.info("BEEVERFORGE_PRODUCT_FOUND_CARD_RECORD_UNREAD ref=%s — a card the breakdown "
                     "found was not checked for a placement", ref, exc_info=True)
            return
        if not never_placed:
            return
        if on_board is None:
            log.info("BEEVERFORGE_PRODUCT_FOUND_CARD_BOARD_UNREAD ref=%s — the board could not "
                     "be read, so a card the breakdown found is left as it is", ref)
            return
        stands = _column_on_the_read(on_board, ref)
        if stands is None:
            why = self._not_this_breakdowns_card(ref, tracker=tracker, requirement=requirement,
                                                 own_repo=not split_repo_ref(ref)[0])
            if why:
                log.info("BEEVERFORGE_PRODUCT_FOUND_CARD_NOT_ON_THE_READ ref=%s — a card the "
                         "breakdown found is not on the board it read and %s, so it is left "
                         "alone", ref, why)
                return
        elif stands != "":
            return
        placed, column, _ = self._filed_through_the_door(str(ref), by=by, tracker=tracker,
                                                         board=board)
        log.info("BEEVERFORGE_PRODUCT_FOUND_CARD_PLACED ref=%s column=%s placed=%s — a card an "
                 "earlier run of the breakdown wrote and never placed", ref, column, placed)

    @staticmethod
    def _not_this_breakdowns_card(ref: str, *, tracker, requirement, own_repo: bool) -> str:
        """Why a card the board read does not hold is NOT one this breakdown wrote, in words for
        the log — `""` when it is: the tracker's own, open, and written by the role's breakdown of
        this requirement (its body says so). One read of the card, and only here."""
        from types import SimpleNamespace

        if requirement is None:
            return "no requirement says whose it is"
        if not own_repo:
            return "belongs to another repository"
        try:
            card = tracker.get_ticket(ref)
        except Exception:  # noqa: BLE001 — unread is not ours: left alone, and said
            log.info("BEEVERFORGE_PRODUCT_FOUND_CARD_UNREAD ref=%s — a card the breakdown found "
                     "could not be read to tell whose it is", ref, exc_info=True)
            return "could not be read"
        if (getattr(card, "state", "") or "open") != "open":
            return "is closed"
        body = str(getattr(card, "raw", "") or "")
        if filed_by_the_product_role(body) != "requirement":
            return "does not say a breakdown wrote it"
        number = getattr(requirement, "number", None)
        if _cited_requirement(body) != number or not _cards_filed_from_the_file(
                [SimpleNamespace(body=body)], getattr(requirement, "path", "") or ""):
            return "serves another requirement"
        return ""

    def _born_in_the_queue(self, tracker, board, *, act: str) -> WriteResult | None:
        """The refusal to file, when a card filed now would be BORN in the pickup column — `None`
        when it would not, or when the question does not arise on this row (#536).

        ASKED BEFORE ANYTHING IS WRITTEN, by each of the three filing writers. On an Azure DevOps
        board a work item is on the board by existing, in the column its first state maps to, and
        the setup guide's process maps `To Do` — the queue. The door's `filed` then placed it in a
        backlog the board did not have, failed, and the poller started work nobody had queued:
        "nothing starts spending on its own" (ADR-0019 §5) broken by the role whose constant
        `FILING_KEY` exists to keep it. A placement after the create cannot repair it — the card
        is in the queue between the two, and for an hour whenever the placement fails — so the
        card is not created at all, and the person who asked is told why and who fixes it.

        AN UNREAD BOARD REFUSES TOO. The question is whether filing starts spending, and a board
        that could not say has not said no; the filing is asked for again in a moment. A board the
        tracker creates no card on by itself (`intake` answers `None`) files as before.

        THE DECISION IS `board.base.intake_held`, the one every writer that creates a card asks
        (#543); this says it in the conversation."""
        from beeverforge.adapters.board.base import intake_held
        from beeverforge.product.voice import filing_held

        born = intake_held(tracker, board)
        if born is None:
            return None
        lang = getattr(getattr(self, "project", None), "language", None)
        if born.queued:
            # A DECISION, NOT A FAILURE (#908): the board was read and says a card filed now would
            # start being built on its own, so the module files nothing on purpose — a hold
            # (`NOT_WAITING`, 409). `unread` and `undeclared` below stay failures: the board could
            # not say, and "could not see" never shares a value with "there is nothing".
            return _held(filing_held("queue", column=str(born.column), language=lang),
                         act=act, why=f"a card filed now is born in {born.column!r}, the "
                                      f"pickup column {born.queue!r} (#536)")
        if born.unknown:
            return _could_not(filing_held("undeclared", language=lang), act=act,
                              cause=born.unknown)
        return _could_not(filing_held("unread", language=lang), act=act,
                          cause="the board could not say where a card filed now would start")

    def _filed_through_the_door(self, ref: str, *, by: str, tracker, board,
                                owed: dict | None = None,
                                just_filed: bool = False) -> tuple[bool, str, bool]:
        """THE CARD JUST WRITTEN GOES THROUGH ITS DOOR (ADR-0055, #414): `filed` puts it in the
        filing column — by the column's name, the board's own write it always was — and forgets
        the role's snapshot, recorded like every other change of a card. Returns whether it was
        placed, the board's own name for the column, and whether the hourly round will place what
        was not (`just_filed` says the card was written this moment, so it is recorded even while
        the tracker cannot be read); `False` is the column-less card no queue
        can see (finding 56), which the caller says — naming the column as the board calls it. A
        placement the board refused is a failed effect of a RECORDED transition, so the hourly
        round places it again — "placement is repairable" used to be a comment.

        THE KEY IS THE GATE, THE NAME IS THE BOARD'S (#496). The three filing writers come here,
        so the one place filing names a column is this one: `FILING_KEY`, never a parameter, and
        the name `stage_column` reads from the deployment's own map — the platform's `Backlog`
        was refused by every board that calls its backlog something else. Asked once, and handed
        to the door as `column_name`, which its placement writes (and the hourly round writes
        again from the record).

        `columns={}`: a card its caller wrote a moment ago is on no column the caller put it in,
        so the door does not read a hosted board for an answer this already has. `board=None` is
        "deliberately do not place" (`_board_or_default`): the card is still filed, on its
        tracker alone.

        `owed` IS THE PROMISE THE FILING MAKES (#414) — the delivery a reported defect, or a card
        asked for in a conversation, is owed (`_track_defect`, `_track_ticket`) — and the door
        opens it with the filing, recorded with it: a promise the ledger did not take is the
        hourly round's to open again, where it used to be a line in the log."""
        from beeverforge.lifecycle import CardEvent, transition

        column = stage_column(board, self.FILING_KEY) if board is not None else ""
        try:
            moved = transition(getattr(self, "project", None), ref, CardEvent.FILED,
                               by=str(by or "") or "the product role",
                               facts={"column": self.FILING_KEY if board is not None else "",
                                      "column_name": column,
                                      **({"just_filed": True} if just_filed else {}),
                                      **({"owed": owed} if owed else {})},
                               tracker=tracker, board=board, columns={})
        except Exception as exc:  # noqa: BLE001 — the card exists; its placement is repairable
            log.info("card %s filed, and its door could not be gone through (%s)", ref, exc)
            return False, column, False
        if moved.refused:
            log.info("card %s filed, and its door refused it: %s", ref, moved.refused)
            return False, column, False
        return (board is None or moved.outcome("place").startswith("placed"), column,
                moved.recorded)

    def _in_repository_terms(self, value, home: str = "", *, product_wide: bool = False):
        """`_in_repository_terms(self, …)`, for a caller holding the module."""
        return _in_repository_terms(self, value, home, product_wide=product_wide)

    def _filing_repo(self, draft, tracker) -> tuple[str, str]:
        """`(repository, said)` — where a card of this draft is filed: the repository the role
        named for it (`target_repo`) ONLY when that is one of the product's `sources:` and not the
        tracker's own, and the tracker can file there (`files_elsewhere`); `""` otherwise, with a
        sentence when a named repository was not honoured (#265 §6.2).

        THE MEMBERSHIP SET BOUNDS IT, NEVER THE MODEL. `target_repo` is a model's answer, and an
        issue filed in a repository outside the product is a card of another client's code on
        this product's board — so a name outside `sources:` is filed where every card was filed
        before this existed, and said."""
        from beeverforge.adapters.tracker.base import files_elsewhere
        from beeverforge.product.config import repo_match
        from beeverforge.product.voice import breakdown_said

        target = str(getattr(draft, "target_repo", "") or "").strip().strip("/")
        default = self._source_repo()
        if not target or (default and repo_match(target, default)):
            return "", ""
        home = self._home_of(draft)
        if not home:
            log.warning("BEEVERFORGE_PRODUCT_TARGET_OUTSIDE_SOURCES project=%s target=%s — not a "
                        "repository of this product; the card is filed in %s",
                        getattr(self.project, "name", "?"), target, default or "its default")
            return "", breakdown_said("outside_sources", default=default, target=target,
                                      language=getattr(self.project, "language", None))
        if not files_elsewhere(tracker):
            return "", breakdown_said("one_place", default=default, home=home,
                                      language=getattr(self.project, "language", None))
        return home, ""

    def _home_of(self, draft) -> str:
        """`_source_named`, as a card may carry it: a source pasted as an address is reduced to the
        repository it names, and a credential in it never reaches a card
        (`card_repo.coordinate`)."""
        from beeverforge.runtime.card_repo import coordinate

        return coordinate(self._source_named(draft))

    def _source_named(self, draft) -> str:
        """The repository of the product's `sources:` that a front's `target_repo` names, when it
        is not this project's own — `""` otherwise (#265 §6.2, #665)."""
        from beeverforge.product.config import repo_match

        target = str(getattr(draft, "target_repo", "") or "").strip().strip("/")
        default = self._source_repo()
        if not target or (default and repo_match(target, default)):
            return ""
        return next((s for s in self._sources() if s and repo_match(target, s)), "")

    def _repository_of_card(self, number: str) -> str:
        """The repository card `number`'s change is in: the one its ref names, or its board keeps
        beside it, else this project's own (`card_repo._ref_repo`). A board that could not be read
        is this project's own here, where only the words about a path turn on it."""
        from beeverforge.runtime.card_repo import _ref_repo

        named, _bare = split_repo_ref(number)
        if named:
            return named
        try:
            return _ref_repo(self.project, number)[0] or self._source_repo()
        except Exception as exc:  # noqa: BLE001 — see the docstring
            log.info("the repository of %s could not be read (%s)", number, str(exc)[:120])
            return self._source_repo()

    def _titled_in(self, repo: str, title: str) -> str | None:
        """An OPEN card titled `title` in `repo`, from the board this pass already read — the
        idempotency `find_ticket` gives the tracker's own repository, for a card filed in another
        one: a retried conversation must not file it twice there either."""
        if not repo:
            return None
        from beeverforge.product.config import repo_match

        for card in self._board_tickets or ():
            where, number = split_repo_ref(card.number, getattr(card, "repo", "")
                                           or self._source_repo())
            if card.state != "closed" and card.title.strip() == title and \
                    repo_match(where, repo):
                return str(card.number)
        return None

    def _issue_url(self, tracker, ref: str) -> str:
        """Where a HUMAN opens the card just filed — ASKED of the tracker, never spelled here.

        This built `https://github.com/{repo}/issues/{n}` by hand, which is the exact call site
        `TrackerAdapter.ticket_url` was put on the port for: *"the platform sends people to
        tickets… and those call sites were building `https://github.com/{repo}/issues/{n}` by
        hand"*. On Azure Boards a work item lives at `/_workitems/edit/{id}` and on Jira at
        `/browse/KEY-1`, so the hand-built string is not merely a dead link — on GitHub Enterprise
        it points at public github.com, where a same-named repository may belong to somebody else.

        THE TRACKER IN HAND, NOT A FRESH ONE. `_file_one` calls this twice per card and already
        holds the adapter it created the ticket with; building another here would authenticate a
        second time per placement and, worse, could resolve a different one than the write used.

        "" when the provider cannot say — which is what the contract allows and what `add_item`
        and `set_column` already tolerate. A placement is repairable; an invented URL is not."""
        try:
            return str(tracker.ticket_url(str(ref)) or "")
        except Exception as exc:  # noqa: BLE001 — the ticket exists; a link is a courtesy
            log.warning("product: the tracker could not name a URL for %s (%s) — placing the card "
                        "without one", ref, exc)
            return ""

    def _source_repo(self) -> str:
        for axis in ("forge", "tracker"):
            ref = getattr(self.project, axis, None)
            if ref is not None and getattr(ref, "repo", None):
                return str(ref.repo)
        # SILENT UNTIL NOW, and it is the first rung of the ladder that decides whether the role
        # is told it can read the product's code. A deployment whose registry names no forge and
        # no tracker degrades every conversation to documentation-only, for ever, with nothing in
        # any log saying why — which is exactly the state that cost an hour of guessing when Nina
        # reported "o que está montado para mim veio vazio".
        log.warning("BEEVERFORGE_PRODUCT_NO_SOURCE_REPO project=%s — neither `forge.repo` nor "
                    "`tracker.repo` is configured, so the code cannot be mounted and every answer "
                    "about current behaviour will be documentation-only",
                    getattr(self.project, "name", "?"))
        return ""

    def _sources(self) -> list[str]:
        """Every source repo of this product — a product spans N, and an issue must name which one
        it lands in."""
        from beeverforge.product.loader import _read_docs_manifest

        docs, _ = _read_docs_manifest(Path(self.context().docs_path))
        return list(docs.sources) if docs else [self._source_repo()]

    def read_unwatched(self, ref: str):
        """Card `ref` as its tracker has it, OUTSIDE THE WATCH OF THE WRITES: a read that fails
        there files a card saying that a write did, and what is asked with a person's every message,
        or for a line of news, is no write."""
        tracker = self._tracker()
        return (tracker._inner if isinstance(tracker, _WatchedWrites) else tracker).get_ticket(ref)

    def _tracker(self):
        """The project's tracker, built the same way the job runner builds it — same repo, same
        board coordinates, same App-token provider — and WATCHED.

        THE MODULE WATCHES WHAT THE MODULE PRODUCES, which is one rule and one place. An adapter
        handed in at a CALL SITE (`file_issues`, `file_defect`, `refine`) is the caller's own and
        is used as it came: every one of those callers is a test, because production reaches the
        forge through this default — the same thing placement had to learn (ADR-0030). Wrapping
        here rather than at each write is what makes the write somebody adds next month covered
        without anybody remembering to wire it."""
        inner = self._given_tracker
        if inner is None:
            from beeverforge.credentials import tracker_token_for
            from beeverforge.factory import bot_token_provider_for

            # THIS PROJECT'S CREDENTIAL, NOT THE PROCESS'S. `tracker_token()` is one value for the
            # whole worker (`BEEVERFORGE_TRACKER_TOKEN` / `BEEVERFORGE_BOT_TOKEN`), and one
            # deployment now hosts
            # projects on different vendors. Handing an Azure Boards adapter the deployment's
            # GitHub PAT is not a failure that announces itself: the adapter presents it as HTTP
            # Basic to dev.azure.com and reads back a 401, so a credential that LOOKS configured
            # fails as if it had been revoked — and a github.com secret has been sent to Microsoft
            # on the way. `forge_token_for` already closed the same hole on the other axis (see
            # `ProductModule.token`); this module was the last reader of the process-wide one, and
            # every other build site in the codebase — the factory, the activities, the CLI, the
            # tech-lead — had already moved.
            #
            # It also matters for the SILENT half: a token that authenticates against the wrong
            # system does not raise, it answers an empty search — F-02 on fx-jira, where a board
            # with a ticket in TO-DO produced a pickup queue of `[]`.
            #
            # Unset `token_env` → `tracker_token()`, byte for byte, for every project that exists.
            tok = tracker_token_for(self.project)
            # Through the REGISTRY: whether this client keeps tickets in GitHub or Jira is the
            # deployment's business, not the product role's.
            from beeverforge.adapters.tracker.registry import build_tracker

            inner = build_tracker(self.project, token=tok,
                                  token_provider=(None if tok else
                                                  bot_token_provider_for(self.project, "tracker")))
        return _WatchedWrites(inner, self._write_outcome)

    # ---- what a person can ASK it to do --------------------------------------------------------

    def triage_board(self, *, token: str | None = None):
        """Read the board and report. Writes NOTHING (ADR-0019 / triage.py): asked or scheduled,
        this role has the least context exactly when it is told to look at everything at once."""
        from beeverforge.product.triage import triage

        tickets, error = self._read_board(token=token)
        if error:
            return None, error
        # Kept for whoever holds this module next: the follow-up pass needs assignees (who to ask)
        # and closed states (what got delivered), and reading the board again to learn what this
        # call already knew would spend the shared GitHub quota twice for one answer. Before this
        # line, `_board_tickets` was only ever set by propose_queue — so on the sweep path it was
        # permanently empty, every question went unowned, and the delivery loop could NEVER close.
        self._board_tickets = tickets
        return triage(tickets, stages=self._stages(tickets)), ""

    def introduce(self, *, areas: list[str] | None = None, with_situation: bool = True,
                  previous_backlog: int | None = None) -> str:
        """Arrive, and say where things stand.

        The situation is part of the introduction rather than a separate message: an agent that
        says hello and nothing else has to be asked a question before it is worth anything, and the
        first thing anybody wants to know is whether the factory is doing something."""
        from beeverforge.product.voice import announcement

        cfg = getattr(self.project, "product", None)
        lang = getattr(self.project, "language", None)
        name = getattr(cfg, "agent_name", "") or ""
        requirements = len(self.context().corpus.requirements)
        state = None
        if with_situation:
            tickets, error = self._read_board()
            if not error:
                state = self._readiness(tickets)
        # arriving still works when the board does not: without a state it introduces itself and
        # says what it would do, which is more use than saying nothing
        return announcement(product=self.project.name, areas=areas, language=lang,
                            agent_name=name, readiness=state, requirements=requirements)

    def status_line(self) -> str:
        """Where things stand: the corpus, and whether this role can see it at all."""
        return self.health()

    def review_needs_action(self, *, token: str | None = None, limit: int = 10):
        """Classify what is parked, using the diagnosis the tech-lead already left on each ticket.

        Reads rather than asks: the diagnosis is a comment on the issue, and two agents conversing
        with no human in the loop is where two mistakes compound with nobody owning the result
        (ADR-0019 §6). Capped, because this costs one model call per parked ticket and a column
        with forty is a column that needs a person, not forty classifications."""
        from beeverforge.product.board import parked_with_diagnosis
        from beeverforge.product.needs_action import Verdict, classify_prompt, review

        ctx = self.context()
        if not ctx.available:
            return None, ctx.reason

        items, error = parked_with_diagnosis(self.project, token=token or self.token, limit=limit)
        # the one board read that does not come through `_read_board` — it happens inside board.py,
        # and it degrades the same way, so it reports through the same seam
        self._board_was_read(error)
        if error:
            return None, error
        if not items:
            return review([], may_act=False, agent_name=self._name(),
                          language=getattr(self.project, "language", None)), ""
        # the comment names the backlog and the queue as THIS board calls them (#502)
        words = self.board_words()

        sandbox, ws = self._workspace()
        role = self._role()
        verdicts = []
        for item in items:
            answer = role.ask_json(
                sandbox=sandbox, workspace=ws,
                prompt=classify_prompt(ticket_number=item.number, title=item.title,
                                       body=item.body, diagnosis=item.diagnosis),
                phase="product_triage")
            answer = _in_repository_terms(self, answer)
            # an unreadable classification is `unclear`, never a cause that would make it ACT
            verdicts.append(
                Verdict(ticket=item.number, **answer) if isinstance(answer, dict)
                else Verdict(ticket=item.number))
        return review(verdicts, may_act=False, agent_name=self._name(),
                      language=getattr(self.project, "language", None), columns=words), ""

    def open_cards_for(self, number: int, *, actor: str, tracker=None, board=_UNSET,
                       conversation: str = "", requester: str = "", documents=None):
        """The official card(s) for a requirement the conversation has just written — BEFORE the
        promise (ADR-0047 §2). Gated: this writes.

        `break_down` refuses a proposal, and rightly: filing work from one used to commit the
        factory to a decision nobody had made. Here the card IS what the requester is about to
        decide on — it lands in Backlog, inert, saying on its face whose acceptance it awaits, and
        the second yes is given on it. A requirement that is off the table gets nothing.

        `conversation` and `requester` are handed to the filing (`file_issues`), and so are the
        `documents` the first yes filed (what a person gave and the requirement depends on)."""
        from beeverforge.product.voice import breakdown_said, requirement_not_found

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return [self._cannot_see_the_product()]
        requirement = ctx.corpus.by_number(number)
        if requirement is None:
            return [WriteResult(ok=False, detail=requirement_not_found(number=number,
                                                                       language=lang),
                                refusal=NOT_FOUND)]
        if not requirement.is_live:
            return [WriteResult(ok=False, detail=breakdown_said("retired", number=number,
                                                                language=lang),
                                refusal=NOT_WAITING)]
        return self.file_issues(requirement, actor=actor, tracker=tracker, board=board,
                                conversation=conversation, requester=requester, asked_for=False,
                                **({"documents": documents} if documents else {}))

    def stamp_acceptance(self, number: int, cards: list[str], *, actor: str, requester: str = "",
                         where: str = "", tracker=None, today: str | None = None):
        """The acceptance, written where the work lives: one comment per card, in the requester's
        name (ADR-0047 §3). Gated like the acceptance it records.

        The requirement already carries who agreed and when — that is the record. This is the
        VISIBLE copy: whoever picks the card up reads that it is a promise, and whose, without
        opening the context repository. A comment that cannot be posted is said, per card, and the
        agreement stands; the copy is a courtesy, never the act."""
        from datetime import UTC, datetime

        from beeverforge.product.voice import acceptance_stamp, breakdown_said

        if not may_act(self.project, actor, via=self._via):
            return [WriteResult(ok=False, detail=unauthorized_message(self.project),
                                refusal=NOT_YOURS)]
        refused = _not_the_requester(getattr(self.project, "product", None), actor=actor,
                                     requester=requester,
                                     language=getattr(self.project, "language", None),
                                     project=self.project)
        if refused:
            return [WriteResult(ok=False, refusal=NOT_YOURS, detail=refused)]
        tracker = tracker or self._tracker()
        day = today or datetime.now(UTC).date().isoformat()
        text = acceptance_stamp(number=number, actor=actor, requester=requester, day=day,
                                where=where, language=getattr(self.project, "language", None),
                                agent_name=self._name())
        results: list[WriteResult] = []
        for ref in cards:
            try:
                tracker.comment(str(ref), text)
                results.append(WriteResult(ok=True, ref=str(ref)))
            except Exception as exc:  # noqa: BLE001 — one card's comment must not lose the others
                # the agreement stands in the requirement; only this card does not show it
                results.append(_could_not(
                    breakdown_said("unstamped", ref=ref,
                                   language=getattr(self.project, "language", None)),
                    act=f"stamp the acceptance on {ref}", cause=exc, ref=str(ref)))
        return results

    def break_down(self, number: int, *, actor: str, asked_for: bool, board=_UNSET,
                   conversation: str = "", requester: str = "", rounds_left: int = 0):
        """Turn one requirement into units of work, filed into Backlog. Gated: this writes.

        `conversation` and `requester` are where the requirement was asked for, when the caller
        knows (the acceptance's second act, `confirm._also_broke_it_down`) — its delivery is
        announced there (#267 slice 3). `rounds_left` is how many rounds of the breakdown follow
        this one, handed to `file_issues` (`ProductBreakdownWorkflow` runs them).

        `asked_for` HAS NO DEFAULT, ON PURPOSE (#182). It says whether a PERSON asked for this
        breakdown — "quebra o requisito 7", the `product_break_down` row — or whether it is the
        automatic second act of an acceptance. The difference decides one case: a requirement
        that came from the code describes behaviour that is already built, so the automatic chain
        files nothing for it, while a person who asks is telling us something the file cannot —
        that the text now says more than the code does. A default would let the next call site
        stay silent on the question, and silence is how the automatic chain reached a 65-entry
        baseline with *"Break the requirement below into issues"*: a caller that does not say
        fails on its first run instead.

        THE SINK ASKS AS WELL AS THE DOORS. Both acceptance doors already read the acceptance's
        own `nothing_to_build` and never get here. This is what stops the door nobody has written
        yet, and an older panel starting the workflow against a newer worker."""
        from beeverforge.product.voice import requirement_not_found

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return [self._cannot_see_the_product()]
        requirement = ctx.corpus.by_number(number)
        if requirement is None:
            return [WriteResult(ok=False, detail=requirement_not_found(number=number,
                                                                       language=lang),
                                refusal=NOT_FOUND)]
        if not requirement.is_promise:
            # A proposal or a reading of the code is not something to build. Filing work from one
            # would commit the factory to a decision nobody has made.
            return [WriteResult(ok=False, detail=_not_a_promise(number, requirement,
                                                                language=lang),
                                refusal=NOT_VALID)]
        if requirement.came_from_the_code and not asked_for:
            from beeverforge.product.voice import nothing_to_build

            # NOT `ok`, AND NOT A FAILURE EITHER — so it carries both. A caller that knows the
            # field reads it and says the right thing. One that does not (an older panel reading
            # this worker's answer) treats it as "nothing was filed" and prints the detail, which
            # is this sentence: why, and how to ask. `ok=True` with no ref would have been counted
            # as a card — "Work filed: ?" — about work that does not exist.
            return [WriteResult(ok=False, refusal=NOT_VALID, nothing_to_build=True,
                                detail=nothing_to_build(
                                    number=number,
                                    language=getattr(self.project, "language", None)))]
        return self.file_issues(requirement, actor=actor, board=board,
                                conversation=conversation, requester=requester,
                                rounds_left=rounds_left, asked_for=asked_for)

    def _name(self) -> str:
        return getattr(getattr(self.project, "product", None), "agent_name", "") or ""

    #: Whether what is done through this module is done by a session, in a conversation
    #: (`roles.desk`): what its notes then say of who asked (`voice.closing_note`).
    in_a_conversation = False

    # ---- keeping the factory busy --------------------------------------------------------------

    #: Where approved work lands. A constant, as in `FILING_KEY`: this is the column the poller
    #: pulls from, so a caller able to name it is a money gate one argument wide. A KEY, and the
    #: board names it (#496) — the platform's `TO-DO` is `A Fazer` on a client's Jira and `To Do`
    #: on an Azure board nobody renamed, and asked for by the platform's name each refused the
    #: promotion. The key is what stays closed.
    QUEUE_KEY = "todo"

    def propose_queue(self, *, limit: int = PROPOSED_AT_ONCE, token: str | None = None,
                      named: list[str] | None = None):
        """What should JOIN THE QUEUE next, in order — and why each one, and why not the others.

        ONLY CARDS NOT AUTHORISED YET. The cards already queued were candidates too, and were
        ordered with the rest: a proposal put five of them in another order and its yes wrote it,
        over an order somebody had authorised. Moving a queued card is an act of its own
        (`queueing`), which names it.

        Returns `(readiness, proposal, error)`. The readiness is arithmetic over the board and is
        true whatever the model says; the ordering is the judgement. Keeping them separate is what
        makes "nothing is ready, these eleven need criteria first" an answer the role can give
        instead of a confident list it invented.

        `named` is the cards the person's own message names: the prompt says they go where the
        person put them, and one still waiting in the backlog that the answer leaves out is told on
        the proposal (`named_left_out`), never left for the person to notice."""
        from beeverforge.product.queue import (
            QueueProposal,
            proposal_prompt,
            whole_batches,
        )
        from beeverforge.product.voice import queue_said
        from beeverforge.runtime import circles

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return None, None, ctx.reason

        tickets, error = self._read_board(token=token, whole=True)
        if error:
            return None, None, error

        # BY KEY, AS THE BOARD NAMES ITS COLUMNS (#502) — `promote` below writes the queue by the
        # board's own name, and this is the read that has to find it there again
        state = self._readiness(tickets)
        self._board_tickets = tickets   # kept so the reply can show titles without reading again
        by_number = {t.number: t for t in tickets}
        # IN THE BACKLOG'S OWN ORDER, which a person writes: the board read lists the card touched
        # last first, and the model read whole whichever forty had been touched
        at = {n: i for i, n in enumerate(self.backlog_order() or ())}
        candidates = [by_number[n] for n in sorted(
            state.ready + state.waiting, key=lambda n: at.get(canonical_ref(n), len(at)))
                      if n in by_number]
        # A CARD FILED WAITING ON A FRONT NOT FILED IS NEVER OFFERED (#487): left out of the
        # candidates — so out of what the confirmation queues — and named, with what it waits on.
        # `readiness` keeps it apart from the ready work (`state.waiting`); it is handed here only
        # to be named
        candidates, said_waiting = _not_waiting(candidates, tickets, lang,
                                                repo=circles.repo_of(self.project))
        # …NOR ONE THE QUEUE WOULD REFUSE FOR ITS REPOSITORY (#1288), named with why: the same
        # question the queue asks after the yes
        from beeverforge.product.voice import queue_left_elsewhere
        from beeverforge.runtime import startable

        elsewhere = startable.not_worked_here(self.project, tickets,
                                              [t.number for t in candidates], language=lang)
        candidates = [t for t in candidates if canonical_ref(t.number) not in elsewhere]
        said_waiting = " ".join(filter(None, (
            said_waiting, queue_left_elsewhere(elsewhere, language=lang))))
        if not candidates:
            return state, QueueProposal(left_waiting=said_waiting, named_left_out=_named_left_out(
                named, by_number, state, ())), ""

        sandbox, ws = self._workspace()
        answer = self._role().ask_json(
            sandbox=sandbox, workspace=ws, phase="product_queue",
            # TITLES AND THE TOTAL. The prompt asks the role to judge whether a non-candidate looks
            # more valuable than what it proposed — over what used to be a list of bare integers,
            # which is a judgement the data cannot support. And the slice below is the caller's,
            # so the renderer could not say it had happened: `candidates[:40]` under a heading
            # reading "Candidates" says "this is everything ready", and 20 tickets could never be
            # proposed while the reply called the list complete.
            prompt=proposal_prompt(
                readiness=state.model_copy(update={
                    "todo": self._in_the_order_they_start(state.todo)}),
                candidates=candidates[:READ_WHOLE],
                by_title=candidates[READ_WHOLE:NAMED_CANDIDATES], limit=limit,
                titles={t.number: t.title for t in tickets},
                total_candidates=len(candidates), named=_on_this_board(named, by_number)))
        if not isinstance(answer, dict):
            return state, None, queue_said("unproposed", language=lang)

        proposal = QueueProposal(**_in_repository_terms(self, answer))
        proposal.left_waiting = said_waiting
        proposal.candidates = len(candidates)
        # never propose something that is not a candidate: a model naming a ticket that is parked,
        # unrefined or imaginary would have a person approving work that cannot start
        allowed = {t.number for t in candidates}
        proposal.items = [i for i in proposal.items if i.ticket in allowed]
        # THE LIMIT CUTS AT A BATCH BOUNDARY, NEVER INSIDE ONE. `[:limit]` was applied straight
        # after the ordering, so a group of three straddling position five was silently split: two
        # queued, one left behind, and staging carrying a change the client cannot exercise —
        # which is the sign-off that releases it to production.
        proposal.items, cut = whole_batches(proposal.items, limit)
        if cut:
            # NAMED, never a silent truncation. "What happened to the rest?" is the first question
            # a proposed queue gets, and an omission with no sentence reads as an oversight. Named
            # as their tracker names them, in the conversation's language (#513).
            trailer = queue_said("left_for_later", cards=[i.ticket for i in cut], language=lang)
            proposal.note = f"{proposal.note} {trailer}".strip() if proposal.note else trailer
        proposal.named_left_out = _named_left_out(named, by_number, state, proposal.items)
        return state, proposal, ""

    def promote(self, numbers: list[str], *, actor: str, board=None) -> list[WriteResult]:
        """Move approved tickets into the queue — the ONE action here that spends money.

        Gated on the allowlist, and ordered: they are moved in the sequence given, because the
        poller pulls in board order and an approved sequence that arrives shuffled is not the
        sequence anybody approved.

        AND RANKED IN IT (#512), because moving them in sequence is not what orders them: the local
        board served its queue by card number, and on Jira a card keeps its rank when it changes
        status, so the poller took whichever card the board already put first. Each card that went
        in is placed after the one before it, THE FIRST AFTER THE LAST CARD ALREADY THERE: the
        cards authorised before this yes keep their order, and one of `numbers` already in the
        queue keeps its place.

        WHAT IT ANSWERS IS SAID IN THE CONVERSATION'S LANGUAGE, the card named as its tracker names
        it (`voice.board_move_said`, #497): `CONT-412` on Jira, never `#CONT-412`.

        A CARD THE BOARD DID NOT RETURN IS ASKED ABOUT, as the edit/close/remove gate asks
        (`actions/catalog.py::_stage`, #752), and so is every card when the batch's read was
        refused: under a Jira `scope_jql` the read is this project's slice, and a card outside it —
        another project's, perhaps running — is refused by name (`holds` answers `False`) or as an
        unreachable board (`None`), never queued. A card the read returned is asked nothing more."""
        from beeverforge.product.voice import board_move_said

        lang = getattr(self.project, "language", None)
        if not may_act(self.project, actor, via=self._via):
            return [WriteResult(ok=False, detail=unauthorized_message(self.project),
                                refusal=NOT_YOURS)]
        board = board or self._board()
        if board is None:
            return [WriteResult(ok=False, detail=board_move_said("unreachable", language=lang),
                                refusal=NOT_REFUSED)]

        from beeverforge.contracts.in_part import why_in_part
        from beeverforge.lifecycle import CardEvent, transition
        from beeverforge.product.voice import _pick

        # ONE tracker for the whole batch, and ONE read of where the cards are: the door asks it
        # for each card (`promoted` is allowed from the backlog, the queue and a park — ADR-0055
        # D2), and a read per card would read the whole board once per card moved.
        tracker = self._tracker()
        # THE BOARD NAMES THE QUEUE (#496): `QUEUE_KEY` is the gate, and the name is what this
        # deployment's board calls it — the platform's `TO-DO` was refused by every board that
        # says anything else, which on Azure Boards is every board nobody renamed. Asked once, for
        # the batch, and handed to the door, whose placement writes it
        queue = stage_column(board, self.QUEUE_KEY)
        try:
            where = board.columns()
        except Exception:  # noqa: BLE001 — unread is what the door reads again, and refuses on
            log.info("could not read the board before queueing", exc_info=True)
            where = None
        # THE QUEUE AS IT STANDS BEFORE ANYTHING MOVES, in the board's order: what joins it is
        # placed after its last card, and None — unread — is never an empty queue
        already: list[str] | None
        try:
            before = board.items_in_status(queue)
            already = [str(n) for n in before]
            if why_in_part(before):
                raise RuntimeError(f"its end was not reached: {why_in_part(before)}")
        except Exception as exc:  # noqa: BLE001 — the cards are queued; their place is said unknown
            log.warning("BEEVERFORGE_QUEUE_END_UNREAD project=%s — the queue could not be read "
                        "before cards joined it (%s); they are not placed",
                        getattr(self.project, "name", "?"), str(exc)[:160])
            already = None
        if already == [] and any(c == queue for c in (where or {}).values()):
            # AN EMPTY ANSWER BESIDE CARDS THE SAME BOARD PLACES THERE is a read that failed and
            # said nothing (a board's own "one bad read must not stop the tick"), never an empty
            # queue: the new cards would be written above them
            log.warning("BEEVERFORGE_QUEUE_END_UNREAD project=%s — the board places cards in %r "
                        "and answered that column empty; the cards that join it are not placed",
                        getattr(self.project, "name", "?"), queue)
            already = None
        out: list[WriteResult] = []
        for number in numbers:
            # A KEY TYPED IN LOWERCASE IS THE SAME CARD (#108): `dar-2` is resolved to the read's
            # own spelling, `DAR-2`, so the lookup, `holds` and the door all see the card the board
            # placed. Only a key the read returned is taken; any other ref stays as it was given.
            # An unread batch resolves nothing here: the door reads the board again and looks the
            # card up through the same `board_key` (`lifecycle/ports.py::Ports.seen`)
            if where is not None and not where.get(str(number)):
                number = board_key(where, number) or number
            # ANOTHER PROJECT'S CARD (review round 2 of #752): `where` is this project's slice of a
            # shared tracker, and the move below reaches the card by key — as `_stage` asks.
            # AN UNREAD BATCH ASKS TOO (PR #884 review, 2026-10-19): with `where is None` skipped,
            # one 429 on the batch read sent the card to the door, whose own read of the board then
            # succeeded and placed web's running card nowhere — `PROMOTED`, ok=True. Unscoped and
            # `holds`-less boards answer True with no request, and go to the door as before
            if where is None or not where.get(str(number)):
                holds = BOARD.ask(board, "holds")
                inside = holds(str(number)) if callable(holds) else True
                if inside is not True:
                    # TWO ANSWERS, NOT ONE (#908): another project's card is a refusal by name, a
                    # conflict with where the card is; a board that could not say is a failure —
                    # "could not see" and "there is nothing" never share a value (lesson 2)
                    if inside is False:
                        out.append(WriteResult(
                            ok=False, refusal=NOT_WAITING, ref=f"#{number}",
                            detail=board_move_said("outside_the_slice", ref=number,
                                                   project=getattr(self.project, "name", ""),
                                                   language=lang)))
                    else:
                        pair = getattr(board, "wrong_pair", None)
                        out.append(WriteResult(
                            ok=False, refusal=NOT_REFUSED, ref=f"#{number}",
                            detail=board_move_said(
                                "wrong_pair" if isinstance(pair, str) else "unreachable",
                                ref=number, project=getattr(self.project, "name", ""),
                                email=pair if isinstance(pair, str) else "", language=lang)))
                    continue
            try:
                # THROUGH THE CARD'S DOOR (ADR-0055, #414): placed in the queue by the board's own
                # name for it (#496), recorded, and the role's snapshot forgotten by the transition
                # that changed the board — not by hand, before anything had
                moved = transition(self.project, f"#{number}", CardEvent.PROMOTED, by=actor,
                                   facts={"column_name": queue}, tracker=tracker,
                                   board=board, columns=where)
                if moved.refused:
                    out.append(_the_door_said(moved, ref=f"#{number}"))
                    continue
                if moved.outcome("place").startswith("placed"):
                    out.append(WriteResult(ok=True, ref=f"#{number}"))
                    continue
                # A PLACEMENT THE BOARD REFUSED IS A FAILED EFFECT OF A RECORDED TRANSITION: the
                # hourly round applies it again, and the sentence says so rather than "no" — naming
                # the card as its tracker spells it (#491): `DAR-10` on Jira, never `#DAR-10`
                said = _pick(_FILING, lang)
                out.append(_could_not(
                    said["queue_retried" if moved.recorded else "queue_refused"].format(
                        number=ref_label(number)),
                    act="queue approved work", cause=moved.outcome("place"), ref=f"#{number}"))
            except Exception as exc:  # noqa: BLE001 — one failure must not lose the rest
                # A CLIENT READS THIS ONE. Both branches of the reply speak it — the whole-failure
                # branch as the entire message, the partial one under a pt-BR headline — so
                # `str(exc)` here made "1 não entraram:" continue into a `gh api graphql` argv
                # carrying the mutation and the board's field ids.
                out.append(_could_not(board_move_said("queue_failed", ref=number, language=lang),
                                      act="queue approved work", cause=exc, ref=f"#{number}"))
        # IN THE ORDER APPROVED (#512), and said on each card what came of it
        # (`WriteResult.ranked`), so the reply promises an order only where it holds.
        #
        # A BOARD WRITE, NOT A CARD'S TRANSITION: the door moved each card into the queue; where it
        # stands among the cards there is no state of the card, and it is written as `reorder`
        # writes the backlog's (#511) — `Rankable.place_after`, through this module's own watched
        # board, so a rank the board refused or that raised is reported like a refused column.
        #
        # THE FIRST AFTER THE LAST CARD THE QUEUE ALREADY HELD, and each next one right after the
        # one
        # before it. It went to the TOP until 2026-12-14, on the reading that a card queued
        # yesterday
        # does not outrank an order just given — but a proposal is an order of NEW work, and its yes
        # put five cards above what somebody had authorised, all day. A card whose place was refused
        # leaves the anchor where it was, so the rest still follow the last one placed. A queue that
        # could not be read before the move has no last card anybody knows: nothing is placed, and
        # the reply says so. A board that cannot rank is said to, for that board only
        # (`voice.queued`): its cards are queued, in the board's own order.
        from beeverforge.adapters.board.base import Rankable

        landed = [r for r in out if r.ok]
        rankable = isinstance(board, Rankable)
        there = {canonical_ref(n) for n in already or ()}
        anchor: str | None = already[-1] if already else None
        for result in landed:
            if not rankable:
                result.ranked = "unrankable"
                continue
            card = canonical_ref(result.ref)
            if card in there:
                result.ranked = "kept"
                continue
            if already is None:
                result.ranked = "not_kept"
                continue
            try:
                kept = bool(board.place_after(issue=card, issue_url=self._issue_url(tracker, card),
                                              after=anchor, column=queue))
            except Exception:  # noqa: BLE001 — the card is queued; only its place is unknown
                log.warning("could not rank %s in %r after %r", card, queue, anchor,
                            exc_info=True)
                kept = False
            result.ranked = "kept" if kept else "not_kept"
            anchor = card if kept else anchor
        if landed and rankable:
            from beeverforge.product.board import forget_board

            forget_board(getattr(self.project, "name", ""))
        return out

    def queue_view(self, number: str, *, actor: str, column: str, board=None) -> dict:
        """What the card's "queue it" control needs on the product view (#562): offered on an open
        card nobody has started and not already in the queue, to a person `promote` would let start
        it — with the words, the queue named as this board names it (#496). A person who may not
        start work is told who can, and gets no button. `{"offered": False}` and nothing else for
        a card already in the queue or taken up.

        A HINT TO THE PAGE, NEVER THE GATE, as `card_view`'s `started` is: the press is
        `product_promote`, whose `promote` asks `may_act` and the card's door again. The question
        asked here is the same `may_act`, so the button is drawn exactly where the row would act.
        The card being open is the caller's to have read."""
        from beeverforge.adapters.board.base import stage_key
        from beeverforge.adapters.board.columns import has_started
        from beeverforge.product.voice import card_queue_controls, card_queue_not_yours

        board = board if board is not None else self._board()
        key = stage_key(board, column) if (board is not None and column) else ""
        if key == self.QUEUE_KEY or has_started(key):
            return {"offered": False}
        lang = getattr(self.project, "language", None)
        queue = stage_column(board, self.QUEUE_KEY) if board is not None else ""
        if not may_act(self.project, actor, via=self._via):
            return {"offered": False,
                    "note": card_queue_not_yours(ref=number, column=queue, language=lang,
                                                 approvers=approvers_of(self.project))}
        return {"offered": True,
                "words": card_queue_controls(ref=number, column=queue, language=lang)}

    def reorder(self, numbers: list[str], *, actor: str, board=None) -> list[WriteResult]:
        """Write the backlog order — the product owner's second verb at the frontier (#33), and
        until now the one that only ever PROPOSED: `propose_queue` said what should start next and
        wrote nothing, so a reprioritisation lived in a chat message until somebody dragged cards.

        THE ORDER IS THE SEQUENCE GIVEN, top first, and it is written as a chain of "after the
        previous one" placements — the primitive every board can honour (`Rankable.place_after`)
        rather than a renumbering none of them wants. Cards not named keep their places below.
        Gated on the allowlist like `promote`, because the next `promote` follows board order and
        an order anybody could write is an order anybody could spend against. Spends nothing itself.

        A BOARD THAT CANNOT RANK SAYS SO. `Rankable` is a capability, not a promise every board
        makes; the refusal names the board rather than raising in a listener. Said like
        `promote`'s, in the conversation's language (#497).

        A CARD OUTSIDE THIS PROJECT'S SLICE IS NOT RANKED (#752): each card is asked of the board's
        `holds`, and one another project's `scope_jql` selects is refused by name (`False`) or as
        an unreachable board (`None`), as `promote` refuses it; the chain goes on from the last
        card placed.

        EACH CARD AMONG THE CARDS OF ITS OWN COLUMN, AND ONLY THERE. Every card was placed in the
        backlog, whatever column it was in, so an order of queued cards was refused whole, and one
        of a backlog card and four queued ones wrote the first alone. The queued cards are ranked in
        the queue and the waiting ones in the backlog, each in the sequence given; a backlog card
        asked AHEAD of a queued one cannot be had where it is, and is refused by name — it goes in
        the queue first (`queueing`), and this spends nothing itself. A card neither waiting nor
        queued has no place to be given. A column this board maps to no stage is the backlog's, as
        it always was."""
        from beeverforge.product.voice import board_move_said

        lang = getattr(self.project, "language", None)
        if not may_act(self.project, actor, via=self._via):
            return [WriteResult(ok=False, detail=unauthorized_message(self.project),
                                refusal=NOT_YOURS)]
        board = board or self._board()
        if board is None:
            return [WriteResult(ok=False, detail=board_move_said("unreachable", language=lang),
                                refusal=NOT_REFUSED)]
        from beeverforge.adapters.board.base import Rankable
        if not isinstance(board, Rankable):
            return [WriteResult(ok=False, detail=board_move_said("unrankable", language=lang),
                                refusal=NOT_VALID)]
        from beeverforge.product.board import forget_board
        from beeverforge.product.queueing import BACKLOG, QUEUE, ahead_of_the_queue
        forget_board(getattr(self.project, "name", ""))
        tracker = self._tracker()
        # the column a row reads the neighbours from is the backlog BY THE BOARD'S NAME (#496) —
        # and, for the cards already in it, the queue by its own
        backlog = stage_column(board, self.FILING_KEY)
        numbers = [str(n) for n in numbers]
        where = self.where_cards_are(numbers, board=board) or {}
        stages = {n: stage or BACKLOG for n, (_ref, stage, _column) in where.items()}
        ahead = set(ahead_of_the_queue(numbers, stages))
        out: list[WriteResult] = []
        previous: dict[str, str | None] = {BACKLOG: None, QUEUE: None}
        project = getattr(self.project, "name", "")
        holds = BOARD.ask(board, "holds")
        for number in numbers:
            # ANOTHER PROJECT'S CARD (PR #884 review, point 3): `place_after` ranks by key, so under
            # a Jira `scope_jql` `reorder(["DAR-1", "DAR-2"])` from api ranked web's running DAR-2
            # (ok=True, measured 2026-10-19). Asked per card: an unscoped or holds-less board
            # answers True with no request, and the order has no batch read to spare a scoped one
            inside = holds(str(number)) if callable(holds) else True
            if inside is not True:
                # as in `promote` (#908): another project's card is a refusal, an unread board a
                # failure
                if inside is False:
                    out.append(WriteResult(ok=False, refusal=NOT_WAITING, ref=f"#{number}",
                                           detail=board_move_said("outside_the_slice", ref=number,
                                                                  project=project, language=lang)))
                else:
                    out.append(WriteResult(ok=False, refusal=NOT_REFUSED, ref=f"#{number}",
                                           detail=board_move_said("unreachable", ref=number,
                                                                  project=project, language=lang)))
                continue
            stage, column = stages.get(number, BACKLOG), where.get(number, ("", "", ""))[2]
            if stage not in previous:
                out.append(WriteResult(ok=False, refusal=NOT_WAITING, ref=f"#{number}",
                                       detail=board_move_said("not_waiting", ref=number,
                                                              column=column, language=lang)))
                continue
            if number in ahead:
                out.append(WriteResult(ok=False, refusal=NOT_WAITING, ref=f"#{number}",
                                       detail=board_move_said(
                                           "ahead_of_the_queue", ref=number, language=lang,
                                           column=column or backlog)))
                continue
            try:
                url = self._issue_url(tracker, number)
                if stage == QUEUE:
                    # RANKED WHERE IT IS, never moved there: a card reaches the queue by `promote`
                    # or by the Tech Lead's ask, and this column is named only for one already in it
                    queue = stage_column(board, self.QUEUE_KEY)
                    placed = bool(board.place_after(issue=number, issue_url=url,
                                                    after=previous[stage], column=queue))
                else:
                    placed = bool(board.place_after(issue=number, issue_url=url,
                                                    after=previous[stage], column=backlog))
                out.append(WriteResult(ok=placed, ref=f"#{number}",
                                       detail="" if placed else board_move_said(
                                           "order_refused", ref=number, language=lang)))
                if placed:
                    previous[stage] = str(number)
            except Exception as exc:  # noqa: BLE001 — one failure must not lose the rest
                out.append(_could_not(board_move_said("order_failed", ref=number, language=lang),
                                      act="reorder the backlog", cause=exc, ref=f"#{number}"))
        # …and what was read while it was being written is not the order the board holds now
        forget_board(getattr(self.project, "name", ""))
        return out

    def unqueue(self, numbers: list[str], *, actor: str, board=None) -> list[WriteResult]:
        """CARDS OUT OF THE QUEUE, back to the backlog, through the filing door (`_filed_through_
        the_door`: the card is put in the filing column by the board's name, and the table never
        lets it while a job holds the card). Its waits and its text are not touched. One result
        for each card, in the order given."""
        from beeverforge.product.board import forget_board
        from beeverforge.product.voice import board_move_said

        lang = getattr(self.project, "language", None)
        if not may_act(self.project, actor, via=self._via):
            return [WriteResult(ok=False, detail=unauthorized_message(self.project),
                                refusal=NOT_YOURS)]
        board = board or self._board()
        if board is None:
            return [WriteResult(ok=False, detail=board_move_said("unreachable", language=lang),
                                refusal=NOT_REFUSED)]
        tracker = self._tracker()
        out: list[WriteResult] = []
        for number in numbers:
            try:
                placed, column, _ = self._filed_through_the_door(
                    f"#{number}", by=actor, tracker=tracker, board=board)
                out.append(WriteResult(ok=placed, ref=f"#{number}", detail="" if placed else
                                       board_move_said("order_failed", language=lang, ref=number)))
            except Exception as exc:  # noqa: BLE001 — one failure must not lose the rest
                out.append(_could_not(board_move_said("order_failed", language=lang, ref=number),
                                      act="take cards out of the queue", cause=exc,
                                      ref=f"#{number}"))
        forget_board(getattr(self.project, "name", ""))
        return out

    def where_cards_are(self, numbers: list[str], *,
                        board=None) -> dict[str, tuple[str, str, str]] | None:
        """`{card as asked: (the card as the board spells it, its stage's neutral key, its
        column)}` from ONE read of the board — `("…", "", "")` for a card the board places nowhere,
        and None when the board could not be read: "could not see" is never "in the backlog"."""
        from beeverforge.adapters.board.base import stage_key

        board = board or self._board()
        read = BOARD.ask(board, "columns")
        try:
            where = read() if callable(read) else None
        except Exception as exc:  # noqa: BLE001 — unread, said by the caller
            log.warning("BEEVERFORGE_PRODUCT_ORDER_UNREAD project=%s — the board could not be read "
                        "to see where %s are (%s)",
                        getattr(self.project, "name", "?"), ", ".join(numbers), str(exc)[:160])
            return None
        if where is None:
            return None
        found = {}
        for number in numbers:
            ref = board_key(where, number)
            column = str(where.get(ref) or "") if ref else ""
            found[str(number)] = (ref or canonical_ref(number),
                                  stage_key(board, column) if column else "", column)
        return found

    def backlog_order(self) -> list[str] | None:
        """The backlog's cards, top first, AS THE BOARD HOLDS THEM — read after an order is written,
        so the reply says what is there. None when the board could not be read. The queue's own
        order is `sight.queue`'s, which says what starts and what waits."""
        board = self._board_to_ask()
        if board is None:
            return None
        try:
            return [canonical_ref(r)
                    for r in board.items_in_status(stage_column(board, self.FILING_KEY))]
        except Exception as exc:  # noqa: BLE001 — unread, said by the caller
            log.warning("BEEVERFORGE_PRODUCT_ORDER_UNREAD project=%s — the backlog could not be "
                        "read back after an order (%s)",
                        getattr(self.project, "name", "?"), str(exc)[:160])
            return None

    def _board_or_default(self, board):
        """The board a filed card is placed on — the real one unless a caller injected something.

        `board=None` WAS THE DEFAULT AND PRODUCTION NEVER OVERRODE IT. Every placement sat behind
        `if board is not None`, supplied only from tests, so the filing column was reached
        by nothing and filed work landed on the board with NO column. It is then invisible to
        `readiness` and `propose_queue`, which match column names exactly — the role could never
        surface it again, while the reply told the client "Estão no Backlog" and the defect reply
        promised "entra na fila de correção quando o time aprovar a próxima leva". Both false, and
        unfalsifiable from inside the conversation.

        An optional argument that only tests supply is the definition of unreachable code. The
        default is now the real board; `None` still means "deliberately do not place", which the
        `_UNSET` sentinel keeps distinguishable — `None` alone could not express both.
        """
        return self._board() if board is _UNSET else board

    def _in_the_order_they_start(self, queued: list[str]) -> list[str]:
        """`queued`, in the order the cards will start — the pickup's own, read once by
        `sight.queue` out of the board read (T6): `readiness().todo` says which cards are queued
        and never their order. A queue that could not be read keeps `queued` as it came."""
        from beeverforge.techlead import sight

        found = sight.queue(self.project, from_the_board=True)
        return sight.in_the_order_they_start(found, list(queued))

    def _held_by_its_job(self, number: str, column: str, key: str, *,
                         actor: str) -> tuple[WriteResult | None, str]:
        """`(the refusal, the column the card is in now)` for a correction of a card whose column
        (`key`) says the factory took it up — asked of the card's REAL STATE (T1,
        `runtime/card_state.py`) where the column cannot say: a needs-action column holds parked
        jobs, questions waiting, merged changes whose delivery is to come — and cards nothing is
        behind. A card no job holds is not started: a STRANDED one is first moved to the backlog
        through its door with one comment (`card_state.settle`), and the correction goes on there.
        `(None, column)` when it may be corrected.

        Every other started column refuses as it did: the engine is asked only where the column
        is ambiguous, so a correction of a card in progress costs no read of the engine."""
        from beeverforge.adapters.board.columns import WAITING_ON_A_PERSON_KEYS
        from beeverforge.product.voice import correction_refused
        from beeverforge.runtime import card_state

        lang = getattr(self.project, "language", None)
        started = WriteResult(ok=False, ref=f"#{number}", refusal=NOT_WAITING,
                              detail=correction_refused("started", number=number, column=column,
                                                        language=lang))
        if key not in WAITING_ON_A_PERSON_KEYS:
            return started, column
        state = card_state.of(self.project, number, board=self._board(), column=(column, key))
        if state.live:
            return started, column
        if state.kind in (card_state.UNREADABLE, card_state.UNKNOWN):
            return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_REFUSED,
                               detail=correction_refused(
                                   "held_unread", number=number, language=lang,
                                   detail=card_state.said(state, language=lang))), column
        if not state.stranded and state.kind != card_state.LEFT:
            return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_WAITING,
                               detail=correction_refused(
                                   "held", number=number, language=lang,
                                   detail=card_state.said(state, language=lang))), column
        now = card_state.settle(self.project, state, by=actor, tracker=self._tracker(),
                                board=self._board())
        if not now:
            # THE DOOR DID NOT MOVE IT (said in the log by `settle`): the card is not started,
            # and it is still where nothing holds it — said as that, and nothing is changed
            return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_REFUSED,
                               detail=correction_refused(
                                   "held_unread", number=number, language=lang,
                                   detail=card_state.said(state, language=lang))), column
        return None, now

    def _board(self):
        """The board this module places cards on — watched, like the tracker and for the same
        reason: a placement that raised, or that answered `False`, leaves a card with no column,
        invisible to the queue for ever, while the reply told the client it was filed."""
        inner = self._given_board
        if inner is None:
            # Through the FACTORY, never by naming a vendor: whether this deployment keeps its
            # board in GitHub Projects or somewhere else is the registry's business, not the
            # product role's.
            from beeverforge.adapters.board import build_board
            from beeverforge.credentials import tracker_token_or_held

            # Per project, for the reason spelled out at `_tracker`: the board axis reads the
            # tracker's credential, and a deployment's GitHub PAT offered to an Azure Boards board
            # is the same wrong-system 401 wearing a different call site. The module's own forge
            # token stands in only for a tracker row that names no variable (#101).
            inner = build_board(self.project, token=tracker_token_or_held(self.project, self.token))
        return None if inner is None else _WatchedWrites(inner, self._write_outcome)

    def _board_to_ask(self, *, unbuilt=None):
        """`_board()` for a question rather than a write — `unbuilt` (`None` unless the caller asks
        otherwise), said in the log, when it cannot be built. A reader and a sentence degrade to
        the platform's own names; neither raises. A gate that must not read "could not build" as
        "no board" (`_outside_the_slice`, #122) passes a sentinel of its own (lesson 2)."""
        try:
            return self._board()
        except Exception as exc:  # noqa: BLE001 — asking what a column is called is not a write
            log.warning("could not build %s's board to ask what its columns are called (%s) — "
                        "reading them by the platform's own names",
                        getattr(self.project, "name", "?"), str(exc)[:200])
            return unbuilt

    def _readiness(self, tickets):
        """`queue.readiness` of one board read, with the cards a work column holds that NO JOB is
        behind taken out of "being worked on" (`card_state.stranded_among`): a stopped job's card
        left In progress made the floor read busy beside a full queue."""
        from beeverforge.product.queue import readiness
        from beeverforge.product.triage import stage_of
        from beeverforge.runtime import card_state

        stages = self._stages(tickets)
        placed = [(t.number, t.column, stage_of(t.column, stages)) for t in tickets
                  if t.state == "open" and not (t.human_owned or t.is_container)]
        return readiness(tickets, stages=stages,
                         stranded=card_state.stranded_among(self.project, placed))

    def _stages(self, tickets) -> dict[str, str]:
        """`{column: stage key}` for one board read, asked of THIS project's board (#502) — what
        `readiness` and `triage` judge by, instead of the platform's names for the columns."""
        from beeverforge.product.board import stages_of

        return stages_of(tickets, self._board_to_ask())

    def board_words(self) -> dict[str, str]:
        """What this project's board calls the two columns the role's sentences name — `{key:
        name}` for the backlog and the queue (#502).

        THE ROLE TOLD A CLIENT "ESTÁ NO BACKLOG" ABOUT A CARD IT HAD JUST PUT IN `PENDÊNCIAS`.
        Since #496 the cards land in the column the board calls the key; the replies kept the
        platform's words, so the person was sent looking on their own board for a column it does
        not have. Asked through the same gate the moves use — the two keys, and nothing else — so a
        sentence can never name a column the role does not file or queue into."""
        board = self._board_to_ask()
        return {self.FILING_KEY: stage_column(board, self.FILING_KEY),
                self.QUEUE_KEY: stage_column(board, self.QUEUE_KEY)}

    # ---- refining what is not ready ------------------------------------------------------------

    _REFINE_SCHEMA = (
        'Return ONLY a JSON object (no prose, no code fences):\n'
        '{"criteria": [str], "out_of_scope": [str], "questions": [str], "cites": int|null}\n'
        '`criteria` are observable statements: someone reading them can say whether the change is '
        'done, without opening the code. Never write HOW to build it — that is not yours, and a '
        'criterion phrased as an implementation is one the reviewer cannot check.\n'
        '`questions` is for what you could not determine. An empty list on a vague ticket is a '
        'warning sign, not a success: say what a person still has to answer.'
    )

    def _what_a_refine_meets(self, number: str, *, language):
        """`(refusal, card)` — asked before the person is, and before the write. A card that has its
        criteria already is `ok` and `existed`: nothing to write, and nothing to ask for."""
        from beeverforge.adapters.tracker.parse import criteria_heading
        from beeverforge.product.queue import has_criteria
        from beeverforge.product.voice import card_said, refine_would_be_ignored

        # `read_board`'s error is written for an operator and NAMES THE REPOSITORY, so what is said
        # is the card's own sentence (`_the_card_on_the_board`), never that error
        refusal, ticket, _tickets = self._the_card_on_the_board(number, act="refine",
                                                                language=language)
        # STILL THIS PROJECT'S (#377): the snapshot keeps a card relabelled out of the slice
        refusal = refusal or self._outside_the_slice(number, act=f"refine #{number}",
                                                     language=language)
        if refusal is not None:
            return refusal, None
        if has_criteria(ticket):
            return WriteResult(ok=True, ref=f"#{number}", existed=True,
                               detail=card_said("has_criteria", language=language)), None
        if criteria_heading(ticket.body or "") is not None:
            # see `voice._REFINE_WOULD_BE_IGNORED`: an appended set under the first section is a
            # set the parser never reads, and the next refine would append another
            return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_WAITING,
                               detail=refine_would_be_ignored(number=number,
                                                              language=language)), None
        return None, ticket

    def _what_an_align_meets(self, number: str, *, language):
        """`(refusal, card)` — asked before the person is, and before the write. The slice is asked
        as `_what_a_refine_meets` asks it (#377)."""
        refusal, card, _tickets = self._the_card_on_the_board(number, act="align",
                                                              language=language)
        return refusal or self._outside_the_slice(number, act=f"align #{number}",
                                                  language=language), card

    def refine(self, number: str, *, actor: str, tracker=None):
        """Give a backlog ticket something testable to be judged against.

        The most common reason a job parks is a ticket nobody can evaluate, and rewriting one is
        exactly this role's layer: WHAT must be true, never how. A ticket that already states
        something testable is left alone — improving prose nobody complained about is how an agent
        churns a board and teaches people to stop reading its comments."""
        # THE REF IS THE PROVIDER'S OPAQUE STRING (C-05). Normalised here rather than
        # trusted, because the callers are a chat entry and a board read: `#412`, `412`
        # and a stray space are the same card, and `t.number == number` is an identity
        # test that fails silently on the difference.
        number = canonical_ref(number)
        from beeverforge.product.voice import card_said, criteria_counted, refine_note

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        if not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)

        refusal, ticket = self._what_a_refine_meets(number, language=lang)
        if refusal is not None:
            return refusal

        sandbox, ws = self._workspace()
        answer = self._role().ask_json(
            sandbox=sandbox, workspace=ws, phase="product_refine",
            # IN ENGLISH, LIKE EVERY INSTRUCTION TO THE ROLE (#535): the criteria come back in
            # the project's language, which the phase's language directive sets
            prompt=("This card does not say when it would be done, so it would be refused at "
                    "intake. Write what has to be true for it to count as done, at the level of "
                    "the PRODUCT.\n\n"
                    f"## Card #{ticket.number} — {ticket.title}\n\n{ticket.body}\n\n"
                    + self._REFINE_SCHEMA))
        criteria = (answer or {}).get("criteria") or []
        if not isinstance(answer, dict) or not criteria:
            return WriteResult(ok=False, refusal=NOT_REFUSED, ref=f"#{number}",
                               detail=card_said("no_criteria", language=lang))

        # the role's words, with its paths as the card's repository reads them (journey 0, #640)
        answer = _in_repository_terms(self, answer, self._repository_of_card(number))
        body = _with_criteria(ticket.body, answer, agent=self._name(), language=lang)
        tracker = tracker or self._tracker()
        # TWO WRITES, TWO OUTCOMES — the rule `close_card` states, and the third card writer to
        # need it. One `try` around both makes a note that failed report the REWRITE as a failure,
        # and here that answer is not merely wrong, it is self-repairing in the worst direction:
        # the criteria are on the card, the client is told they are not, and the next attempt —
        # theirs or the sweep's — reads a card it believes still has none and appends a SECOND set
        # under its own heading. That is the two-sets-on-one-card state `_ALSO_CALLED` exists to
        # repair, manufactured by the repair.
        try:
            card_text.write(tracker, f"#{number}", ticket.body or "", body)
        except Exception as exc:  # noqa: BLE001 — a chat listener must not see a traceback
            return _could_not(card_said("refine_failed", number=number, language=lang),
                              act=f"refine #{number}", cause=exc, ref=f"#{number}")
        from beeverforge.product.board import forget_board

        # BEFORE the second write, not after it: what we cached describes a card that no longer
        # exists, and `has_criteria` is read from that snapshot. Leaving the invalidation behind a
        # write that can fail is what turns a lost note into a duplicated set of criteria.
        forget_board(getattr(self.project, "name", ""))
        detail = criteria_counted(len(criteria), language=lang)
        try:
            tracker.comment(f"#{number}", refine_note(
                criteria=len(criteria), questions=answer.get("questions") or (), language=lang,
                agent_name=self._name()))
        except Exception as exc:  # noqa: BLE001 — the criteria landed; the note only repeats them
            # `detail` ON AN OK RESULT MEANS WHAT THE WRITE DID NOT DO — the reading `close_card`
            # and `align_card` share, and the reason the reply that speaks it must not ALSO claim
            # the note (their headlines take that as a flag). Announcing a comment that does not
            # exist is the same act as announcing a card that was never closed.
            log.warning("BEEVERFORGE_PRODUCT_REFINE_UNEXPLAINED card=#%s (%s) — the criteria were "
                        "written "
                        "and the comment attributing them was not", number, exc)
            detail = card_said("refine_unnoted", number=number, language=lang)
        return WriteResult(ok=True, ref=f"#{number}", detail=detail)

    # ---- maintaining the cards themselves --------------------------------------------------------

    def what_only_it_carries(self, number: str, survivor: str) -> Carried | None:
        """What card `number` carries that `survivor` does not, read off the board — None when
        either card could not be read there (#567).

        THE PERSON'S YES IS GIVEN ON THIS. The role offered to close a card "or" another as if
        they were equal, and the one it was asked to close was the only card carrying the
        requirement's first front: its title said less than its criteria. A close in favour of
        another card now says, before the yes, the criteria the closed card states and the
        survivor does not, and the requirement it executes when the survivor executes another or
        none. From the board snapshot this module already reads, so it costs no extra call."""
        tickets, error = self._read_board(whole=True)
        if error:
            return None
        bodies = {canonical_ref(t.number): t.body or "" for t in tickets}
        closing, staying = bodies.get(canonical_ref(number)), bodies.get(canonical_ref(survivor))
        if closing is None or staying is None:
            return None
        return only_in(closing, staying)

    def correction_blocked(self, number: str) -> tuple[str, int]:
        """`(why, requirement)` a correction of card `number` would be refused after the yes: the
        word of `_CORRECTION_REFUSED` (`closed`, `requirement`, `board`) and, for `requirement`,
        the number the card carries out (0 when its body names none); `("", 0)` when nothing is
        known against it or the card could not be read. Asked by the engine BEFORE it stages the
        correction, with the predicates `correct_card` itself uses."""
        from beeverforge.product.authoring import requirement_a_card_executes

        tickets, error = self._read_board(whole=True)
        card = None if error else next(
            (t for t in tickets if t.number == canonical_ref(number)), None)
        if card is None:
            return "", 0
        why = _correction_blocked_by(card)
        carried = requirement_a_card_executes(card.body or "")
        return why, carried or 0

    def close_card(self, number: str, *, actor: str, in_favour_of: str | None = None,
                   reason: str = "") -> WriteResult:
        """Close one card, naming the one that stays — the hand behind a decision already taken.

        THIS DID NOT EXIST, AND A DECISION WAS LOST TO ITS ABSENCE. On 2026-07-31 she proposed
        closing #511 in favour of #288, an authorised person confirmed, she answered "Registrado o
        pedido junto ao time" — and nothing happened. #511 stayed open, the next queue proposal put
        it first, and the client had been invited to check a board for a request nobody had made.
        The same class as "aposentar" before `drop` existed: an everyday product act with no
        operation behind it, so the agent describes instead of acting.

        ONE ACT, LINKED BOTH WAYS. The closing comment names the survivor and travels with the
        close itself; the survivor is told what was folded into it. A close with no pointer leaves
        the next reader asking why work disappeared, and a pointer with no close leaves the
        duplicate on the board — which is precisely the state this repairs.

        `actor` is the person's id, the thing `may_act` checks, and it is written as it is — no
        vendor's mention syntax around it (#266 slice 6).

        Deliberately does NOT require the requirements corpus: this is bookkeeping on the board,
        and making it wait on a documentation checkout would leave a duplicate open because a
        different repository was unreachable.
        """
        # THE REF IS THE PROVIDER'S OPAQUE STRING (C-05). Normalised here rather than
        # trusted, because the callers are a chat entry and a board read: `#412`, `412`
        # and a stray space are the same card, and `t.number == number` is an identity
        # test that fails silently on the difference.
        number = canonical_ref(number)
        in_favour_of = canonical_ref(in_favour_of) or None
        if not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        # NOT A DELIVERY, said here where the conversation's close is decided (see `_close_one`)
        return self._close_one(number, actor=actor, in_favour_of=in_favour_of, reason=reason,
                               delivered=False)

    def _outside_the_slice(self, number: str, *, act: str, language) -> WriteResult | None:
        """The answer for a card the snapshot holds but this project's slice may not — `None` when
        the act may go on (#122).

        THE SNAPSHOT IS NOT THE SLICE. The board is refreshed with `list_tickets(updated_since=…)`
        within the project's scope (`product/board.py::_refresh`), and a card relabelled out of a
        shared Jira project's slice IS updated, but that search no longer returns it and Jira's
        `removed_since` answers `[]`: it stays in the snapshot until the full sweep
        (`_FULL_AFTER`). So the act asks the board's `holds` for the card, as `promote` does.

        Three answers, as there: `False` is another project's card, refused by name with the same
        sentence `promote` answers; `None` is a slice that could not be asked, a failure and never
        "inside", answered with `promote`'s own "could not reach the board"; `True` goes on.

        A BOARD THAT COULD NOT BE BUILT IS A SLICE THAT COULD NOT BE ASKED (PR #311 review): the
        construction raising is `None`, not "inside" — lesson 2. A project with NO board
        (`build_board` answering `None`: tickets only, a configuration, `adapters/board/factory.py`)
        and a board with no `holds` (local, GitHub) have no slice to leave and go on; so does an
        unscoped Jira board (`True` with no request). None of the three costs a request (lesson
        10)."""
        from beeverforge.product.voice import board_move_said

        board = self._board_to_ask(unbuilt=_UNSET)
        if board is _UNSET:
            inside = None
        else:
            holds = BOARD.ask(board, "holds")
            inside = holds(str(number)) if callable(holds) else True
        if inside is True:
            return None
        if inside is False:
            return WriteResult(ok=False, refusal=NOT_WAITING, ref=f"#{number}",
                               detail=board_move_said("outside_the_slice", ref=number,
                                                      project=getattr(self.project, "name", ""),
                                                      language=language))
        return _could_not(board_move_said("unreachable", language=language), act=act,
                          cause=RuntimeError(f"the board could not say whether {number} is in "
                                             f"this project's slice"),
                          ref=f"#{number}")

    def _what_a_close_meets(self, number: str, in_favour_of: str | None, *, language):
        """`(refusal, the card that stays)` — asked before the person is, and before the write."""
        from beeverforge.product.voice import card_said

        refusal, card, tickets = self._the_card_on_the_board(number, act="close",
                                                             language=language)
        if refusal is not None:
            return refusal, None
        if card.state != "open":
            # A BUSINESS ANSWER, NOT A BREAKAGE. Somebody got there first — say so and stop; the
            # confirmation that authorised this was about a card that no longer needs it.
            return WriteResult(ok=False, refusal=ALREADY_CLOSED, existed=True, ref=f"#{number}",
                               detail=card_said("already_closed", number=number,
                                                language=language)), None
        # STILL THIS PROJECT'S (#122): the snapshot keeps a card relabelled out of the slice
        outside = self._outside_the_slice(number, act=f"close #{number}", language=language)
        if outside is not None or in_favour_of is None:
            return outside, None
        survivor = next((t for t in tickets if t.number == in_favour_of), None)
        if survivor is None:
            return WriteResult(ok=False, refusal=NOT_FOUND, detail=card_said(
                "survivor_missing", number=number, other=in_favour_of, language=language)), None
        if survivor.state != "open":
            # THE BOARD IS READ WITH `--state all`, so a card closed last month is on this list
            # and passes the check above. Folding work into it closes both and the work is
            # tracked nowhere — worse than the dangling pointer refused just above, because
            # this one reads as correct on the way past. `_orphans` applies the same rule.
            return WriteResult(ok=False, refusal=ALREADY_CLOSED, detail=card_said(
                "survivor_closed", number=number, other=in_favour_of, language=language)), None
        return None, survivor

    def _close_one(self, number: str, *, actor: str, in_favour_of: str | None, reason: str,
                   delivered: bool = False, event: str = "closed") -> WriteResult:
        """`close_card` once the person is authorised — shared with `withdraw_card` (#384), so the
        close a card's own control asks for IS this role's close, not a copy of it.

        `delivered` is False on every close a person asks for in the conversation. It is True only
        for a card the factory already finished (Done), closed from the card itself: that work DID
        ship, and recording it as withdrawn would drop it from every account of what was delivered
        — the board's own close decides the same way (`catalog._card_close`, #162)."""
        from beeverforge.product.voice import card_said, closing_note, survivor_note

        lang = getattr(self.project, "language", None)
        refusal, survivor = self._what_a_close_meets(number, in_favour_of, language=lang)
        if refusal is not None:
            return refusal

        tracker = self._tracker()
        # NOT A DELIVERY. This act takes an item off the list of work — "deixa de ser algo a
        # fazer", in the words the client confirms — which is the opposite of shipping it. Left as
        # the default, `#511` (closed as a duplicate of `#288` at a client's request) came back
        # marked completed and read as delivered work everywhere downstream.
        #
        # THROUGH THE CARD'S DOOR (ADR-0055), whose close is the port's seam (#203) and whose row
        # of the table does what this close did by hand — forgetting the snapshot — and what it
        # never did: the promise about the card cancelled, its requester told, its preview down.
        from beeverforge.lifecycle import transition

        moved = transition(self.project, f"#{number}", event, by=actor, why=reason,
                           facts={"delivered": delivered,
                                  "note": closing_note(in_favour_of=in_favour_of, actor=actor,
                                                       reason=reason, language=lang,
                                                       agent_name=self._name(),
                                                       in_a_conversation=self.in_a_conversation)},
                           tracker=tracker)
        if moved.refused:
            return _the_door_said(moved, ref=f"#{number}", existed=True)
        if moved.outcome("close").startswith("failed") and not moved.recorded:
            return _could_not(card_said("close_failed", number=number, language=lang),
                              act=f"close #{number}", cause=RuntimeError(moved.outcome("close")),
                              ref=f"#{number}")
        detail = ""
        if survivor is not None:
            try:
                tracker.comment(f"#{in_favour_of}",
                                survivor_note(closed=number, actor=actor, reason=reason,
                                              language=lang, agent_name=self._name(),
                                              in_a_conversation=self.in_a_conversation))
            except Exception as exc:  # noqa: BLE001 — the close happened; only the pointer is lost
                log.warning("BEEVERFORGE_PRODUCT_CLOSE_UNLINKED closed=#%s survivor=#%s (%s) — the "
                            "surviving card does not say what was folded into it", number,
                            in_favour_of, exc)
                detail = card_said("close_unlinked", number=number, other=in_favour_of,
                                   language=lang)
        return WriteResult(ok=True, ref=f"#{number}", detail=detail)

    def withdraw_card(self, number: str, *, actor: str, reason: str, remove: bool = False,
                      delivered: bool = False, vouched: bool = False) -> WriteResult:
        """Close a card, or remove one nobody has started, BECAUSE A PERSON ASKED FROM THE CARD
        ITSELF — the hand behind both surfaces' "Close card" and "Remove from the board" (#384).

        WHY THE PRODUCT ROLE'S PATH, AND NOT THE BOARD'S. #150 made a card this role opened the
        product owner's, and it stays so: the board does not close it behind the role's back. But
        the board REFUSING was the whole answer, and the refusal sent the person off to find a
        conversation and say in words what a button could have done. So the board asks the role,
        and the role writes — through `_close_one`, which is `close_card`'s own close, and through
        the tracker's own removal — and the conversation the card was asked in is told (by the
        card's door, ADR-0055). #150's rule for EDITS is untouched: changing what a card says still
        goes through the conversation, where the requirement and the card move together.

        WHO MAY, AND ON WHOSE AUTHORITY — three, of which only the first is `may_act`:

            a product admin          `may_act`, as for every write here;
            the person who asked     the card's own requester: dropping what you asked for
                                     yourself, before anybody has started, needs nobody's yes;
            an operator              `vouched` — the ROW says so: a floor row, which only a
                                     floor admin reaches, or the product view's row for an
                                     admin whose credential may enter the floor. A
                                     product-scoped credential is never vouched for.

        WHAT THIS DOES NOT DECIDE: WHETHER THE CARD MAY BE TOUCHED YET. The stage gate — no removal
        once the factory took the card up, no close while a job is on it — needs the board and the
        engine, and lives with the rows that hold both (`catalog._withdraw_refusal`), which ask it
        before calling this.

        `remove` asks the tracker's own removal (`tracker/base.py::remove_ticket`): the local board
        deletes the card and keeps an audit line; a row that can only close closes, and the answer
        says so. `delivered` is the column's word for a close (#162), passed by the row that read
        it; a delivered close tells no conversation that the work "will not be built"."""
        from beeverforge.product.speaker import is_guest
        from beeverforge.product.voice import card_withdrawn_result

        number = canonical_ref(number)
        reason = (reason or "").strip()
        lang = getattr(self.project, "language", None)
        if not (vouched or may_act(self.project, actor, via=self._via)
                or (actor and not is_guest(actor) and self._asked_by(number) == actor)):
            # ITS OWN SENTENCE, NOT `unauthorized_message`: that one is about writing a REQUIREMENT
            # down, and this person asked to drop a card — the sentence names who can.
            return WriteResult(ok=False, refusal=NOT_YOURS, detail=card_withdrawn_result(
                ref=number, how="not_yours", language=lang, approvers=approvers_of(self.project)))

        # THE CONVERSATION IS TOLD BY THE CARD'S DOOR (ADR-0055), once per transition, for every
        # way a card leaves the table — not only this one, which was the only path that told it
        if remove:
            return self._remove_one(number, actor=actor, reason=reason)
        # a card the factory finished closes as delivered (#162) — `closed`, which cancels nothing;
        # anything else is a card the person withdrew
        result = self._close_one(number, actor=actor, in_favour_of=None, reason=reason,
                                 delivered=delivered, event="closed" if delivered else "withdrawn")
        if result.ok and not result.detail:
            # THE ONE `delivered` FOR THE RECORD AND THE SENTENCE (#534): the record above wrote
            # `completed` for a finished card, and the answer said "not done" — #162 again, from
            # the sentence's side
            result.detail = card_withdrawn_result(ref=number, how="delivered" if delivered
                                                  else "closed", language=lang)
        return result

    def _asked_by(self, number: str) -> str:
        """Who asked for this card, as the card records it — `""` when it records nobody or could
        not be read, which authorises nothing."""
        try:
            ticket = self._tracker().get_ticket(f"#{number}")
        except Exception as exc:  # noqa: BLE001 — "could not tell" authorises nobody
            log.info("could not read #%s to tell who asked for it (%s)", number, exc)
            return ""
        return str(getattr(ticket, "requester", "") or "").strip()

    def _remove_one(self, number: str, *, actor: str, reason: str) -> WriteResult:
        """Remove one card through the tracker's own removal, or close it where the row has none —
        and say which, because only one of the two leaves the card in a tracker's history."""
        from beeverforge.product.voice import card_said, card_withdrawn_result, closing_note

        lang = getattr(self.project, "language", None)
        tickets, error = self._read_board(whole=True)
        if error:
            return _could_not(card_said("board_unreadable", language=lang),
                              act=f"remove #{number}", cause=error)
        card = next((t for t in tickets if t.number == number), None)
        if card is None:
            return WriteResult(ok=False, detail=card_said("not_found", number=number,
                                                          language=lang),
                               refusal=NOT_FOUND)
        if card.state != "open":
            return WriteResult(ok=False, refusal=ALREADY_CLOSED, existed=True, ref=f"#{number}",
                               detail=card_said("already_closed", number=number, language=lang))
        # STILL THIS PROJECT'S (#122), as `_close_one` asks
        outside = self._outside_the_slice(number, act=f"remove #{number}", language=lang)
        if outside is not None:
            return outside
        # THROUGH THE CARD'S DOOR (ADR-0055): the tracker's own removal, then what a removal means
        # for the promise, the requester, the preview and the snapshot
        from beeverforge.lifecycle import CardEvent, transition
        moved = transition(self.project, f"#{number}", CardEvent.REMOVED, by=actor, why=reason,
                           facts={"note": closing_note(in_favour_of=None, actor=actor,
                                                       reason=reason, language=lang,
                                                       agent_name=self._name(),
                                                       in_a_conversation=self.in_a_conversation)},
                           tracker=self._tracker())
        if moved.refused:
            return _the_door_said(moved, ref=f"#{number}", existed=True)
        if moved.outcome("remove").startswith("failed") and not moved.recorded:
            return _could_not(card_said("remove_failed", number=number, language=lang),
                              act=f"remove #{number}", cause=RuntimeError(moved.outcome("remove")),
                              ref=f"#{number}")
        return WriteResult(ok=True, ref=f"#{number}", detail=card_withdrawn_result(
            ref=number, how="removed" if moved.outcome("remove") == "removed" else "only_closed",
            language=lang))

    def correct_card(self, number: str, *, actor: str, text: str = "",
                     title: str = "", criteria: list[str] | tuple[str, ...] = (),
                     gate=None, vouched: bool = False,
                     parts: dict | None = None) -> WriteResult:
        """Correct what a card this role opened from a request or a defect says (#156).

        THE ONE WAY SUCH A CARD CHANGES. #150 decided that a card this role opened is the product
        owner's: the board refuses to edit, close or reopen it, and the change is asked for here.
        A requirement card already had that path (change the requirement, then `align_card`); a
        request or a defect had none, so a request written down wrong could only be closed and
        asked for again, losing its number and its thread.

        WHAT IS REPLACED, AND WHAT GOES WITH IT. `text` replaces the section that holds what was
        asked (`O que foi pedido`) or what is happening (`O que está acontecendo`); `title` renames.
        The criteria `refine` wrote were derived from the old text, so they are removed with it and
        the reply offers to write new ones: criteria describing a request that no longer exists are
        what an agent would build. The card keeps the old text, in a comment.

        NOT ONCE THE FACTORY HAS IT, for the reason `card_edit` refuses: an agent works from the
        text it read at pickup. A column this platform does not map refuses too: it cannot say.

        EXCEPT THE BAR, AT THE MERGE GATE, WITH ANOTHER PASS (#448). `criteria` replaces the card's
        acceptance criteria. On a card the factory has taken up it is admitted ONLY when `gate` is
        the engine's own answer for THIS card that its job waits on a person and may be sent back
        (`adjust.gate_of`) — never while a job is running on it — and only alone: what was asked
        and the title stay. The caller is `send_back`, which sends the pass right after, so the
        pass and its review read the corrected bar; a correction at the gate with no pass would be
        a target moved with nobody building to it. Measured live on #1000007: the role rewrote the
        two loose criteria in the conversation and had no hand to write them with.

        WHO MAY: a product admin (`may_act`), as for every correction — and at the merge gate also
        the card's own requester, and an operator a row vouches for, `withdraw_card`'s rule (#384):
        the person who tried the change judges it, and correcting the bar of what they asked for
        with the pass they asked for needs nobody's yes. The LAST gate admits it the same way
        (#448 slice 4, `adjust.pass_gate_of`): the pass is a new change, built to the bar it reads.

        THE PARTS OF A CARD, FOR A CALLER THAT GIVES THEM (#1276): `parts` holds the ones that
        change, `{"objective": str, "criteria": [{"must", "proof"}], "out_of_scope": [str]}`, and
        is what a session corrects a card by. It wrote the body itself before: a closed card was
        rewritten, no comment kept the old text or said who changed it, and a card the classic
        pens wrote could not be corrected at all, because it has no `Objective` section. The same
        gates and the same one write as every correction, with two differences. The card of a
        requirement is admitted: its parts say HOW the promise is built, and the promise is in the
        document, which nothing here changes. And on a card with no `Objective`
        that part is the section that holds what was asked. With `parts` None every
        line of this method does what it did.

        TWO WRITES, TWO OUTCOMES (`close_card`): the correction, then the note. A note that failed
        is reported on a SUCCESS, never as a failure of the correction that landed.
        """
        from beeverforge.adapters.board.base import stage_key
        from beeverforge.adapters.board.columns import has_finished, has_started
        from beeverforge.product import new_text
        from beeverforge.product.voice import (
            also_on_it_said,
            card_said,
            correction_note,
            correction_refused,
            criteria_counted,
        )

        number = canonical_ref(number)
        # the role's words, with its paths as the card's repository reads them (journey 0, #640)
        home = self._repository_of_card(number)
        text, title = _in_repository_terms(self, [(text or "").strip(), (title or "").strip()],
                                                home)
        bar = list(dict.fromkeys(" ".join(str(c).split())
                                 for c in _in_repository_terms(self, list(criteria or ()), home)
                                 if str(c).strip()))
        # A TEXT THAT BRINGS ITS OWN CRITERIA GIVES THE BAR: they went out with the old ones,
        # and the card was left with none
        text, its_own = _without_its_bar(text)
        bar = bar or its_own
        lang = getattr(self.project, "language", None)
        if what_exists_refused((parts or {}).get("context")):
            return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_VALID,
                               detail=correction_refused("context_heading", number=number,
                                                         language=lang))
        parts = _the_parts(self, parts, home)
        bar = bar or [c["must"] for c in parts.get("criteria") or ()]
        # THE GATE THE ENGINE ANSWERED, FOR THIS CARD, OPEN — and a correction of the bar alone
        at_the_gate = bool(bar and not text and not title and gate is not None
                           and getattr(gate, "open", False)
                           and canonical_ref(getattr(gate, "card", "")) == number)
        if not (may_act(self.project, actor, via=self._via)
                or (at_the_gate and (vouched or self.asked_for(number, actor)))):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)

        tickets, error = self._read_board(whole=True)
        if error:
            return _could_not(card_said("board_unreadable", language=lang),
                              act=f"correct #{number}", cause=error)
        card = next((t for t in tickets if t.number == number), None)
        if card is None:
            return WriteResult(ok=False, detail=correction_refused("not_found", number=number,
                                                                   language=lang),
                               refusal=NOT_FOUND)
        blocked = _correction_blocked_by(card)
        if blocked == "closed":
            return WriteResult(ok=False, refusal=ALREADY_CLOSED, existed=True, ref=f"#{number}",
                               detail=correction_refused("closed", number=number, language=lang))
        # STILL THIS PROJECT'S (#122), as `_close_one` asks
        outside = self._outside_the_slice(number, act=f"correct #{number}", language=lang)
        if outside is not None:
            return outside
        if blocked == "requirement" and parts:
            blocked = ""
        if blocked:
            return WriteResult(ok=False, ref=f"#{number}", detail=correction_refused(
                "requirement" if blocked == "requirement" else "board", number=number,
                language=lang), refusal=NOT_VALID)
        kind = filed_by_the_product_role(card.body or "")
        column = (card.column or "").strip()
        if column:
            # THE SAME SEAM THE BOARD'S OWN GATE USES (#231). This asked `key_for` for the key with
            # `options.get("columns")` as the map, and `ProviderRef.options` is `dict[str, str]`:
            # on a Jira deployment that refused every correction as "a column this platform does
            # not map", and on one that HAD typed the option it raised `TypeError` into a chat.
            # The row holds the deployment's names (`adapters/board/base.py::Staged`).
            key = stage_key(self._board(), column)
            # THE MERGE GATE ADMITS THE BAR, AND NOTHING ELSE DOES (#448). A column cannot tell a
            # job waiting on a person from one at work — `in_review` holds both, and a pass
            # rewriting the pull request too — so the admission is the ENGINE's answer for this
            # card (`at_the_gate`), and a card the factory finished is never reopened by it.
            if not key or (has_started(key) and not (at_the_gate and not has_finished(key))):
                # THE COLUMN SAYS STARTED; THE CARD'S REAL STATE DECIDES (T1): a needs-action
                # column also holds cards no job is behind, which are corrected after all
                refusal, column = (self._held_by_its_job(number, column, key, actor=actor)
                                   if key else (WriteResult(
                                       ok=False, ref=f"#{number}", refusal=NOT_WAITING,
                                       detail=correction_refused("unmapped", number=number,
                                                                 column=column, language=lang)),
                                                column))
                if refusal is not None:
                    return refusal

        tracker = self._tracker()
        rename = TRACKER.ask(tracker, "update_title") if title else None
        if title and rename is None:
            return WriteResult(ok=False, refusal=NOT_VALID, ref=f"#{number}",
                               detail=correction_refused("rename", number=number, language=lang))

        before = card.body or ""
        if parts_not_told_apart(before, parts, kind):
            return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_VALID,
                               detail=correction_refused("parts_unclear", number=number,
                                                         language=lang))
        after, old_text, removed = _corrected(before, kind, text) if text else (before, "", None)
        after, parts_were = _with_the_parts(after, parts, kind, card.title or "")
        old_bar: list[str] = []
        if bar:
            # what it said before is read in the card, never in what the new text already cleared
            after, old_bar = _with_the_bar(after, bar)[0], _with_the_bar(before, bar)[1]
        if after != before:
            # EACH PROOF STAYS BESIDE ITS OWN CRITERION: the fence is read by position
            after = proofs_follow_their_criteria(before, after)
        if parts.get("criteria"):
            from beeverforge.product.authoring import with_proves_with

            try:
                proven = with_proves_with(after, [c["proof"] for c in parts["criteria"]])
            except ValueError as exc:
                return _could_not(correction_refused("failed", number=number, language=lang),
                                  act=f"correct #{number}", cause=exc, ref=f"#{number}")
            parts_were.update({"proofs": ""} if proven != after else {})
            after = proven
        # …and the same words given to a card of an earlier text say that they hold for this one too
        bar_changed = bool(bar) and (new_text.is_held(before) or (
            [_as_said(c) for c in old_bar] != [_as_said(c) for c in bar]))
        text_changed = bool(text) and _as_said(old_text) != _as_said(text)
        title_changed = bool(title) and title != (card.title or "").strip()
        if not text_changed and not title_changed and not bar_changed and not parts_were:
            return WriteResult(ok=True, existed=True, ref=f"#{number}")
        if not text_changed or bar:
            removed = None      # a bar given is not criteria taken away

        from beeverforge.product.board import forget_board

        failed = correction_refused("failed", number=number, language=lang)
        landed = {"title_changed": title_changed, "residue": ""}
        also = also_on_it_said(also_on_it(before, after), lang)
        # A CRITERION MOVED BETWEEN CARDS MAY BE LEFT ON NONE: said, never refused
        if bar_changed and parts.get("criteria"):
            also = " ".join(filter(None, [also, self._left_uncarried(card, tickets, before, bar)]))

        def write() -> WriteResult | None:
            """The text, then the title — TWO WRITES, TWO OUTCOMES. The act of a transition, always
            (ADR-0055 D9 amended 2026-10-05): before the factory takes the card up, of its own
            `edited`; at a gate, of the `resumed` its caller is in (`send_back`), whose pass reads
            the bar this writes."""
            if text_changed or bar_changed or parts_were:
                try:
                    card_text.write(tracker, f"#{number}", before, after)
                except Exception as exc:  # noqa: BLE001 — a chat listener must not see a traceback
                    return _could_not(failed, act=f"correct #{number}", cause=exc,
                                      ref=f"#{number}")
                forget_board(getattr(self.project, "name", ""))   # what we cached is now wrong
            if landed["title_changed"]:
                try:
                    rename(f"#{number}", title)
                except Exception as exc:  # noqa: BLE001 — the text may have landed; the title did not
                    if not (text_changed or bar_changed or parts_were):
                        return _could_not(failed, act=f"rename #{number}", cause=exc,
                                          ref=f"#{number}")
                    log.warning("BEEVERFORGE_PRODUCT_CORRECT_UNRENAMED card=#%s (%s) — the text "
                                "was corrected and the title was not", number, exc)
                    landed.update(title_changed=False, residue=correction_refused(
                        "unrenamed", number=number, language=lang))
                else:
                    forget_board(getattr(self.project, "name", ""))
            return None

        def note() -> str:
            return correction_note(
                kind=kind, actor=actor, old_text=old_text, old_title=card.title or "",
                text_changed=text_changed, title_changed=bool(landed["title_changed"]),
                criteria_removed=removed is not None, language=lang, agent_name=self._name(),
                bar_changed=bar_changed, old_bar=old_bar, with_a_pass=at_the_gate,
                parts_were=parts_were) + (f"\n\n{also}" if also else "")

        unnoted = correction_refused("unnoted", number=number, language=lang)
        if at_the_gate:
            # THE BAR AT A GATE IS THE ENGINE'S HALF OF `resumed` (#448 slice 6): this runs inside
            # that transition's act, which records the decision once the pass is sent too
            refusal = write()
            if refusal is not None:
                return refusal
            residue = str(landed["residue"])
            try:
                tracker.comment(f"#{number}", note())
            except Exception as exc:  # noqa: BLE001 — the correction landed; only its record is lost
                log.warning("BEEVERFORGE_PRODUCT_CORRECT_UNNOTED card=#%s (%s) — the card was "
                            "corrected and does not say what it said before", number, exc)
                residue = " ".join(filter(None, [residue, unnoted]))
        else:
            # BEFORE THE FACTORY TAKES IT UP, A CORRECTION IS `edited` (ADR-0055, #448 slice 6):
            # the text is the transition's act, and the note is its comment — the door's, the same
            # on every row (D6)
            from beeverforge.lifecycle import CardEvent, transition

            # THE NOTE IS THE WRITE'S TO NAME — whether the title landed is known only once the act
            # ran, and the door reads its facts after its act (`catalog._card_edit`'s way)
            facts = {}

            def act() -> WriteResult | None:
                refusal = write()
                if refusal is None:
                    facts["note"] = note()
                return refusal

            # THE GATE'S OWN READ OF THE BOARD, handed to the door (#162): the column this method
            # just judged the card by is the one the door judges it by — never a second read
            moved = transition(self.project, f"#{number}", CardEvent.EDITED, by=actor,
                               facts=facts, act=act, tracker=tracker,
                               board=self._board() if column else None,
                               columns={number: column} if column else {})
            if moved.answer is not None:
                return moved.answer
            if moved.refused:
                return _the_door_said(moved, ref=f"#{number}")
            residue = str(landed["residue"])
            if moved.outcome("comment").startswith("failed"):
                log.warning("BEEVERFORGE_PRODUCT_CORRECT_UNNOTED card=#%s (%s) — the card was "
                            "corrected and does not say what it said before", number,
                            moved.outcome("comment"))
                residue = " ".join(filter(None, [residue, unnoted]))
        if residue:
            return WriteResult(ok=True, ref=f"#{number}", detail=residue, also=also)
        # A MEASURE, NOT A RESIDUE (`confirm._unfinished`): how many criteria went with the old
        # text, which the reply turns into the offer to write new ones.
        return WriteResult(ok=True, ref=f"#{number}",
                           detail=("" if removed is None
                                   else criteria_counted(removed, language=lang)), also=also)

    def _left_uncarried(self, card, tickets, before: str, bar: list[str]) -> str:
        """The sentence naming the criteria of `card`'s requirement that no card carries once its
        criteria are `bar`, "" when every one is carried or the requirement cannot be read."""
        from beeverforge.adapters.tracker.parse import parse_ticket_body
        from beeverforge.product.voice import uncarried_said

        number = requirement_a_card_executes(card.body or "")
        ctx = self.context() if number else None
        if not ctx or not ctx.available:
            return ""
        old = [c.text for c in parse_ticket_body(
            id="", title="", body=before, repo="").acceptance_criteria]
        found = _split_uncovers(ctx.corpus.by_number(number), tickets, card, bar, old)
        return uncarried_said(found[1], getattr(self.project, "language", None)) \
            if found and found[0] == "uncovered" else ""

    def _what_a_split_meets(self, number: str, *, only_the_waits: bool, ctx, language):
        """`(refusal, card, the requirement it executes, every card)` — what a correction of how the
        work is split meets on the card itself, asked before the person is and before the write."""
        from beeverforge.product.voice import card_said, correction_refused

        tickets, error = self._read_board(whole=True)
        if error:
            return (_could_not(card_said("board_unreadable", language=language),
                               act=f"correct the split of #{number}", cause=error), None, None, [])
        # A KEY TYPED IN LOWERCASE IS THE SAME CARD (as in `board_key`): `dar-7`, said in a
        # conversation, is looked up, compared and written as the board spells it
        number = _as_the_board_spells(tickets).get(number.upper(), number)
        card = next((t for t in tickets if t.number == number), None)
        if card is None:
            return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_FOUND,
                               detail=correction_refused("not_found", number=number,
                                                         language=language)), None, None, []
        if card.state != "open":
            return WriteResult(ok=False, ref=f"#{number}", refusal=ALREADY_CLOSED, existed=True,
                               detail=correction_refused("closed", number=number,
                                                         language=language)), None, None, []
        outside = self._outside_the_slice(number, act=f"correct the split of #{number}",
                                          language=language)
        if outside is not None:
            return outside, None, None, []
        kind = filed_by_the_product_role(card.body or "")
        if kind != "requirement" and not only_the_waits:
            if kind:
                return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_VALID,
                                   detail=correction_refused(
                                       "split_not_requirement", number=number,
                                       language=language)), None, None, []
            return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_VALID,
                               detail=correction_refused("board", number=number,
                                                         language=language)), None, None, []
        requirement = (None if kind != "requirement" or not ctx.available else
                       ctx.corpus.by_number(requirement_a_card_executes(card.body or "") or 0))
        if not only_the_waits and (requirement is None or not requirement.is_live):
            return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_VALID,
                               detail=correction_refused(
                                   "split_requirement_gone", number=number,
                                   language=language)), None, None, []
        return None, card, requirement, tickets

    def _taken_up(self, number: str, column: str, *, language) -> WriteResult | None:
        """The refusal for a card whose column says, WITHOUT ASKING THE ENGINE, that the factory
        took it up, or that no stage is mapped to — None for any other, a needs-action column
        included: what holds a card there is the engine's to say, at the write."""
        from beeverforge.adapters.board.base import stage_key
        from beeverforge.adapters.board.columns import WAITING_ON_A_PERSON_KEYS, has_started
        from beeverforge.product.voice import correction_refused

        stage = stage_key(self._board(), column) if column else "backlog"
        if stage and (not has_started(stage) or stage in WAITING_ON_A_PERSON_KEYS):
            return None
        if stage:
            return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_WAITING,
                               detail=correction_refused("started", number=number, column=column,
                                                         language=language))
        return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_WAITING,
                           detail=correction_refused("unmapped", number=number, column=column,
                                                     language=language))

    def correct_split(self, number: str, *, actor: str,
                      criteria: list[str] | tuple[str, ...] | None = None,
                      depends_on: list[str] | tuple[str, ...] | None = None,
                      verified_by: dict[str, str] | None = None,
                      because: str = "") -> WriteResult:
        """Correct HOW THE WORK IS SPLIT on a card of a requirement, with the requirement untouched
        (lot 3 S2; #1015): which criteria the card carries, how each is verified, and which
        cards it waits for.

        TWO PATHS, TWO MEANINGS. A change to what the product PROMISES goes through the requirement
        and then `align_card`; a change to how the cards share the promise is made here, because it
        moves nothing the client agreed to. `correct_card` refuses a requirement's card and says
        which path is which (`voice.correction_refused("requirement")`).

        ONLY WHILE THE REQUIREMENT IS IN FORCE (not replaced, not dropped) and only on a card it
        produced. NOT ONCE THE FACTORY HAS THE CARD, for the reason `correct_card` and `card_edit`
        refuse: an agent works from the text it read at pickup.

        NO CRITERION OF THE REQUIREMENT IS LOST. Coverage is read now, never stored: the
        requirement's criteria (`What must be true`) against the union of the criteria of every
        card that executes it, compared as `norm_criterion` reads them. A change that leaves a
        criterion of the requirement with no card is refused, naming it; and a criterion of this
        card that matches none of the requirement's is dropped only when every criterion of the
        requirement is carried word for word by some card — else it may be the requirement's, in
        other words, and the change is refused as ambiguous.

        WRITES the new text in place (every other line of the card as it was), and a comment with
        the old text, as `correct_card` does, through the same door (`edited`).

        WHAT A CARD WAITS FOR IS A PERSON'S DECISION HERE, ON ANY CARD NOT STARTED (#1025). The
        Tech Lead decides it for a card nobody decided for, and a person must always be able to
        overrule — the card a person typed on the board included, which carries out no requirement.
        So a correction of `depends_on` alone is taken on any open card the factory has not taken
        up; criteria and checks stay a requirement's card's. `depends_on=[]` is "it waits for
        nothing", a lasting answer; written with who decided (`actor`), when, and `because` — the
        person's reason — and written even when the list is the same as before, when nobody had
        decided it.
        """
        from beeverforge.adapters.board.base import stage_key
        from beeverforge.adapters.board.columns import has_started
        from beeverforge.adapters.tracker.parse import parse_ticket_body
        from beeverforge.product.voice import correction_refused, split_note, wait_cannot_be

        number = canonical_ref(number)
        lang = getattr(self.project, "language", None)
        only_the_waits = criteria is None and not verified_by and depends_on is not None
        # WHAT A CARD WAITS FOR IS ALSO THE TECH LEAD'S TO DECIDE, in its own seat and in its own
        # name, and nothing else of a split is (the person who overrules it is any admin)
        its_lead = only_the_waits and actor == "techlead" and self._via == "techlead"
        if not (its_lead or may_act(self.project, actor, via=self._via)):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()

        refusal, card, requirement, tickets = self._what_a_split_meets(
            number, only_the_waits=only_the_waits, ctx=ctx, language=lang)
        if refusal is not None:
            return refusal
        spelled = _as_the_board_spells(tickets)
        number = str(card.number)   # as the board spells it
        column = (card.column or "").strip()
        if column:
            stage = stage_key(self._board(), column)
            if not stage:
                return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_WAITING,
                                   detail=correction_refused("unmapped", number=number,
                                                             column=column, language=lang))
            if has_started(stage):
                # the card's REAL state decides, never the column's name (T1)
                refusal, column = self._held_by_its_job(number, column, stage, actor=actor)
                if refusal is not None:
                    return refusal

        before = card.body or ""
        old_criteria = [c.text for c in parse_ticket_body(
            id="", title="", body=before, repo="").acceptance_criteria]
        new_criteria = (list(dict.fromkeys(
            " ".join(re.sub(r"^\s*(?:[-*+]\s*)?(?:\[[ xX]\]\s*)?", "", str(c)).split())
            for c in criteria if str(c).strip()))
                        if criteria is not None else None)
        body = before

        if new_criteria is not None and requirement is not None and [
                _as_said(c) for c in new_criteria] != [_as_said(c) for c in old_criteria]:
            problem = _split_uncovers(requirement, tickets, card, new_criteria, old_criteria)
            if problem:
                if problem[0] == "uncovered":
                    return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_VALID,
                               detail=correction_refused(
                                   "uncovered", number=number, detail=problem[1], language=lang))
                return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_VALID,
                               detail=correction_refused(
                                   "ambiguous", number=number, detail=problem[1], language=lang))
            body = _with_the_listed_bar(body, new_criteria)
            criteria_changed = True
        else:
            criteria_changed = False
        carried = new_criteria if new_criteria is not None else old_criteria

        was = parse_ticket_body(id=f"#{number}", title="", body=before, repo="")
        old_waits = _waits_as_written(was)
        undecided = was.waits_decided is None
        waits_changed = False
        waits: list[str] = []
        if depends_on is not None:
            waits = list(dict.fromkeys(
                _as_a_card_ref(spelled.get(canonical_ref(d).upper(), d))
                for d in depends_on if str(d).strip()))
            # A PERSON'S DECISION IS THEIRS EVEN WHEN IT EQUALS THE ONE ON THE CARD: the list the
            # Tech Lead decided, said again by a person, is re-stamped with who, when and why —
            # "a person can always overrule, and it sticks". Only the same person saying the same
            # thing again leaves the card as it is.
            was_theirs = (not undecided and was.waits_decided.by == actor
                          and (not because or because == was.waits_decided.because))
            if waits != old_waits or undecided or not was_theirs:
                bad = _a_wait_that_cannot_be(number, waits, tickets, stood=was.depends_on,
                                             default_repo=self._source_repo())
                if bad:
                    return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_VALID,
                               detail=correction_refused(
                                   "dependency", number=number, language=lang,
                                   detail=wait_cannot_be(bad, language=lang)))
                try:
                    body = with_depends_on(body, waits, by=actor, at=_now_utc(),
                                           because=because)
                except ValueError as exc:
                    return _could_not(correction_refused("failed", number=number, language=lang),
                                      act=f"correct the split of #{number}", cause=exc,
                                      ref=f"#{number}")
                waits_changed = True

        old_verified = _verified_by_of(before)
        verified_changed = False
        if verified_by:
            asked = {" ".join(str(k).split()): " ".join(str(v).split())
                     for k, v in verified_by.items() if str(v).strip()}
            known = {norm_criterion(c) for c in carried}
            stray = next((k for k in asked if norm_criterion(k) not in known), None)
            if stray is not None:
                return WriteResult(ok=False, ref=f"#{number}", refusal=NOT_VALID,
                               detail=correction_refused(
                                   "verified_unknown", number=number, detail=stray, language=lang))
            if asked and asked != old_verified:
                body = _with_the_verification(body, asked)
                verified_changed = True

        if not (criteria_changed or waits_changed or verified_changed):
            return WriteResult(ok=True, existed=True, ref=f"#{number}")

        tracker = self._tracker()
        failed = correction_refused("failed", number=number, language=lang)

        def act() -> WriteResult | None:
            try:
                card_text.write(tracker, f"#{number}", before, body)
            except Exception as exc:  # noqa: BLE001 — a chat listener must not see a traceback
                return _could_not(failed, act=f"correct the split of #{number}", cause=exc,
                                  ref=f"#{number}")
            from beeverforge.product.board import forget_board

            forget_board(getattr(self.project, "name", ""))
            facts["note"] = split_note(
                actor=actor, criteria=old_criteria if criteria_changed else None,
                depends=old_waits if waits_changed else None,
                now_depends=waits if waits_changed else None,
                verified=[f"{k} — {v}" for k, v in old_verified.items()] if verified_changed
                else None, language=lang, agent_name=self._name(),
                undecided=undecided, of_a_requirement=requirement is not None,
                because=because if waits_changed else "")
            return None

        from beeverforge.lifecycle import CardEvent, transition

        # a plain assignment, not an annotated one: the guard reads the door's facts where bound
        facts = {}
        moved = transition(self.project, f"#{number}", CardEvent.EDITED, by=actor, facts=facts,
                           act=act, tracker=tracker, board=self._board() if column else None,
                           columns={number: column} if column else {})
        if moved.answer is not None:
            return moved.answer
        if moved.refused:
            return _the_door_said(moved, ref=f"#{number}")
        if moved.outcome("comment").startswith("failed"):
            log.warning("BEEVERFORGE_PRODUCT_CORRECT_UNNOTED card=#%s (%s) — the split was "
                        "corrected and the card does not say what it said before", number,
                        moved.outcome("comment"))
            return WriteResult(ok=True, ref=f"#{number}", detail=correction_refused(
                "unnoted", number=number, language=lang))
        return WriteResult(ok=True, ref=f"#{number}")

    # ---- another pass on a change that waits on its requester (#448) ---------------------------

    def asked_for(self, number: str, actor: str) -> bool:
        """Whether `actor` is the person this card records as having asked for it — never a guest,
        never nobody (`withdraw_card`'s rule, #384)."""
        from beeverforge.product.speaker import is_guest

        return (bool(actor) and not is_guest(actor)
                and self._asked_by(canonical_ref(number)) == actor)

    def may_send_back(self, number: str, actor: str, *, vouched: bool = False) -> bool:
        """WHO MAY send a card's change back for another pass — #384's three, for the card's own
        controls: an operator a row vouches for, a product admin (`may_act`), and the person who
        asked for the card. The third is the point (#448): the requester judges the change, and
        "routing their judgement through another person is the gap" (#448, *Not the fix*)."""
        return (vouched or may_act(self.project, actor, via=self._via)
                or self.asked_for(number, actor))

    def prepare_adjustment(self, number: str, *, actor: str, conversation: str = "",
                           reply: str = "", request: str = "", language: str | None = None):
        """What the conversation stages when a person says what is still wrong with a change that
        waits on them — an `adjust.Prepared`: the pass drafted from the conversation and the bar
        it must meet, or the sentence to say instead (#448).

        READ-ONLY, like `compose_card`: nothing is written until the yes, and the draft runs in a
        room with nothing to open (`cards.in_a_room`), never under the product's semaphore. The
        cheap refusals come first — who may, then the engine's gate — so no model is spent on a
        pass that could not be sent."""
        from beeverforge.product import adjust, cards
        from beeverforge.product.voice import adjust_said, correction_refused

        number = canonical_ref(number)
        lang = language or getattr(self.project, "language", None)
        if not self.may_send_back(number, actor):
            return adjust.Prepared(said=adjust_said("not_yours", ref=number, language=lang,
                                                    approvers=approvers_of(self.project)))
        # THE MERGE GATE, OR THE LAST ONE (#448 slice 4): a change already in, waiting before the
        # product's users, is sent back too — as a new change (`Gate.merged`)
        gate = adjust.pass_gate_of(self.project, number)
        if not gate.open:
            return adjust.Prepared(gate=gate, said=adjust_said(gate.why, ref=number,
                                                               passes=gate.passes, language=lang,
                                                               factory=gate.factory))
        try:
            body = getattr(self._tracker().get_ticket(f"#{number}"), "raw", "") or ""
        except Exception as exc:  # noqa: BLE001 — a card that cannot be read is not drafted from
            log.info("could not read #%s to draft another pass (%s)", number, exc)
            return adjust.Prepared(gate=gate, said=correction_refused("not_found", number=number,
                                                                      language=lang))
        kind = filed_by_the_product_role(body)
        # THE BAR IS MOVED ONLY WHERE `correct_card` MAY MOVE IT: a card this role opened from a
        # request or a defect. A requirement's card changes with its requirement; a card a person
        # wrote is theirs. The pass is still sent — and the proposal says the bar stays.
        keeps = "" if kind in _WHAT_WAS_ASKED else "requirement" if kind == "requirement" \
            else "board"
        harness = self._agent
        if harness is None:
            from beeverforge.adapters.agent import build_product

            harness = build_product(self.project)
        drafted = adjust.draft(cards.as_json(cards.in_a_room(self.project, harness,
                                                             adjust.DRAFT_PHASE)),
                               number=number, card=body, conversation=conversation,
                               request=request, reply=reply, language=lang,
                               merged=gate.merged)
        if drafted is None:
            return adjust.Prepared(gate=gate, said=adjust_said("undrafted", ref=number,
                                                               language=lang))
        return adjust.Prepared(ok=True, gate=gate, instruction=drafted.instruction,
                               criteria=() if keeps else drafted.criteria, keeps=keeps)

    def send_back(self, number: str, *, actor: str, instruction: str,
                  criteria: list[str] | tuple[str, ...] = (), vouched: bool = False) -> WriteResult:
        """Send the change that waits on this card's requester back for another pass on the same
        pull request, with the card's acceptance criteria corrected first to the bar it must meet
        (#448) — the hand behind the conversation's yes and the card's own control.

        IN THIS ORDER, AND EACH STEP IS WHY THE NEXT IS SAFE:

            who may        `may_send_back` — the requester, a product admin, a vouched operator;
            the gate       the ENGINE's answer for this card: waiting on a person, no pass running,
                           budget left (`adjust.gate_of`) — a refusal says what happens instead;
            the bar        `correct_card` with that gate: the pass reads the card when it starts
                           (`machine.repair_ci` reads the ticket), so the correction lands first;
            the pass       `adjust.send_back`, through the seam every answer crosses.

        A PASS THAT COULD NOT BE SENT AFTER THE BAR MOVED says both: the correction stands — it is
        what the person agreed — and the pass is what to ask for again.

        THROUGH THE CARD'S DOOR (#448 slice 6, ADR-0055 amended 2026-10-05): `resumed`, whose act is
        the bar and the pass — the engine's half of the person's decision, between the door's
        `allowed` and its record. A pass the job did not take records nothing."""
        from beeverforge.product import adjust
        from beeverforge.product.voice import adjust_said

        number = canonical_ref(number)
        lang = getattr(self.project, "language", None)
        said = (instruction or "").strip()
        if not said:
            return WriteResult(ok=False, refusal=NOT_VALID, ref=f"#{number}",
                               detail=adjust_said("empty", ref=number, language=lang))
        if len(said) > adjust.INSTRUCTION_LIMIT:
            return WriteResult(ok=False, refusal=NOT_VALID, ref=f"#{number}", detail=adjust_said(
                "too_long", ref=number, length=len(said), limit=adjust.INSTRUCTION_LIMIT,
                language=lang))
        if not self.may_send_back(number, actor, vouched=vouched):
            return WriteResult(ok=False, refusal=NOT_YOURS, ref=f"#{number}",
                               detail=adjust_said("not_yours", ref=number, language=lang,
                                                  approvers=approvers_of(self.project)))
        gate = adjust.pass_gate_of(self.project, number)
        if not gate.open:
            return _the_gate_said(gate.why, ref=f"#{number}", detail=adjust_said(
                gate.why, ref=number, passes=gate.passes, language=lang, factory=gate.factory))
        landed = {"corrected": False, "residue": ""}

        def the_bar_and_the_pass() -> WriteResult | None:
            """The engine's half, between the door's `allowed` and its record: the bar, then the
            pass. Its refusal is the person's answer, and nothing is recorded."""
            if any(str(c).strip() for c in criteria or ()):
                fixed = self.correct_card(number, actor=actor, criteria=list(criteria),
                                          gate=gate, vouched=vouched)
                if not fixed.ok:
                    return fixed
                landed.update(corrected=not fixed.existed, residue=" ".join(
                    filter(None, [str(fixed.detail or ""), fixed.also])))
            # AT THE LAST GATE, THE GATE'S OWN ANSWER (#448 slice 4): a new change of the card
            why = adjust.send_back(self.project, number, instruction=said, by=actor,
                                   merged=gate.merged)
            if not why:
                return None
            detail = adjust_said(why, ref=number, passes=gate.passes, language=lang,
                                 factory=gate.factory)
            if landed["corrected"]:
                detail += " " + adjust_said("corrected_anyway", ref=number, language=lang)
            return _the_gate_said(why, ref=f"#{number}", detail=detail)

        from beeverforge.lifecycle import CardEvent, transition

        pass_number = (gate.passes - gate.left + 1
                       if gate.passes is not None and gate.left is not None else None)
        moved = transition(self.project, f"#{number}", CardEvent.RESUMED, by=actor,
                           why=" ".join(said.split())[:280],
                           facts={"gate": "last" if gate.merged else "merge",
                                  "pr_url": gate.pr_url, "pass_number": pass_number or 0,
                                  "note": ""},
                           act=the_bar_and_the_pass, tracker=self._tracker())
        if moved.answer is not None:
            return moved.answer
        if moved.refused:
            return _the_door_said(moved, ref=f"#{number}")
        # THE FACTS, AND ON SUCCESS `detail` IS ONLY WHAT DID NOT LAND (`confirm._unfinished`): the
        # headline is composed by whoever answers the person, from these (`adjust.headline`)
        return adjust.Sent(ok=True, ref=f"#{number}", detail=str(landed["residue"]),
                           corrected=bool(landed["corrected"]), passes=gate.passes,
                           merged=gate.merged, pass_number=pass_number)

    def adjust_view(self, number: str, *, actor: str, vouched: bool = False) -> dict:
        """What the card's "send back for another pass" control needs on the product view (#448):
        whether it is offered to THIS person, the card's criteria to edit, the words, and — when no
        pass can be sent — what happens instead.

        ASKED ONLY OF A CARD THE FACTORY HAS TAKEN UP AND NOT FINISHED (the caller's column), so
        the engine is not asked about every card a person opens — and so every refusal SAYS WHY
        (#668). A bare `{"offered": False}` drew nothing on the owner's page: journey 0's owner, an
        admin, opened a card waiting at the human merge gate and saw no Send back and no sentence.
        Whoever may not send it back is told so; every reason the gate gives has its sentence."""
        from beeverforge.adapters.tracker.parse import parse_ticket_body
        from beeverforge.product import adjust
        from beeverforge.product.voice import adjust_controls, adjust_said

        number = canonical_ref(number)
        lang = getattr(self.project, "language", None)
        if not self.may_send_back(number, actor, vouched=vouched):
            return {"offered": False, "note": adjust_said("not_yours", ref=number, language=lang,
                                                          approvers=approvers_of(self.project))}
        gate = adjust.pass_gate_of(self.project, number)       # the last gate too (#448 slice 4)
        if not gate.open:
            return {"offered": False, "note": adjust_said(gate.why, ref=number,
                                                          passes=gate.passes, language=lang,
                                                          factory=gate.factory)}
        try:
            body = getattr(self._tracker().get_ticket(f"#{number}"), "raw", "") or ""
        except Exception as exc:  # noqa: BLE001 — the control is a courtesy; the row asks again
            log.info("could not read #%s to draw its pass control (%s)", number, exc)
            body = ""
        criteria = [c.text for c in parse_ticket_body(id="", title="", body=body,
                                                      repo="").acceptance_criteria]
        return {"offered": True, "left": gate.left, "passes": gate.passes,
                # THE BAR IS EDITABLE ONLY WHERE `correct_card` MAY MOVE IT (`prepare_adjustment`)
                "corrects": filed_by_the_product_role(body) in _WHAT_WAS_ASKED,
                "criteria": criteria,
                "factory": gate.factory,
                "words": adjust_controls(left=gate.left, passes=gate.passes, language=lang,
                                         factory=gate.factory)}

    # ---- a card whose work stopped and waits on a person (#482) --------------------------------

    def may_resume_parked(self, actor: str, *, vouched: bool = False) -> bool:
        """WHO MAY answer a parked card from the product page: a product admin (`may_act`) or an
        operator a row vouches for. The requester alone does not count (`may_send_back` would):
        restarting stopped work is the product's decision, which is the admins' (#482)."""
        return vouched or may_act(self.project, actor, via=self._via)

    def _card_body(self, number: str) -> str | None:
        try:
            return getattr(self._tracker().get_ticket(f"#{number}"), "raw", "") or ""
        except Exception as exc:  # a card that cannot be read is said, never guessed
            log.info("could not read #%s for its parked acts (%s)", number, exc)
            return None

    def parked_view(self, number: str, *, actor: str, vouched: bool = False,
                    asks: tuple[str, ...] | list[str] = ()) -> dict:
        """What the product page's acts on a parked card need (#482): whether they are offered to
        THIS person, whether the card's bar may be narrowed, its criteria to edit and the words —
        or, when nothing is offered, the sentence saying why (`adjust_view`'s shape). `asks` is the
        park's options: a park that asks a question is answered with one of them, on the floor."""
        from beeverforge.adapters.tracker.parse import parse_ticket_body
        from beeverforge.product.voice import parked_controls, parked_said

        number = canonical_ref(number)
        lang = getattr(self.project, "language", None)
        # WHERE THEY ARE ANSWERED (#482): the read-only board's drawer says it, and links there
        where = {"open": parked_said("open", ref=number, language=lang)}
        if not self.may_resume_parked(actor, vouched=vouched):
            approvers = approvers_of(self.project)
            return {**where, "offered": False,
                    "note": parked_said("not_yours", ref=number, language=lang,
                                        approvers=approvers),
                    "may": parked_said("may_ask", ref=number, language=lang, approvers=approvers)}
        if asks:
            note = parked_said("decision", ref=number, options=asks, language=lang)
            return {**where, "offered": False, "note": note, "may": note}
        body = self._card_body(number) or ""
        return {**where, "offered": True,
                "may": parked_said("may_here", ref=number, language=lang),
                "corrects": may_narrow(body),
                "criteria": [c.text for c in parse_ticket_body(id="", title="", body=body,
                                                               repo="").acceptance_criteria],
                "words": parked_controls(lang)}

    def _resume_refused(self, number: str, *, actor: str, said: str, bar: list[str],
                        vouched: bool) -> WriteResult | None:
        """Who may, then what was given — the cheap refusals, before the engine is asked."""
        from beeverforge.product import adjust
        from beeverforge.product.voice import parked_said

        lang, limit = getattr(self.project, "language", None), adjust.INSTRUCTION_LIMIT
        if not self.may_resume_parked(actor, vouched=vouched):
            return WriteResult(ok=False, refusal=NOT_YOURS, ref=f"#{number}", detail=parked_said(
                "not_yours", ref=number, language=lang, approvers=approvers_of(self.project)))
        if not said and not bar:
            return WriteResult(ok=False, refusal=NOT_VALID, ref=f"#{number}",
                               detail=parked_said("empty", ref=number, language=lang))
        if len(said) > limit:
            return WriteResult(ok=False, refusal=NOT_VALID, ref=f"#{number}", detail=parked_said(
                "too_long", ref=number, length=len(said), limit=limit, language=lang))
        return None

    def _the_park_hears_adjust(self, number: str) -> bool:
        from beeverforge.product import parked

        found = (parked.read(self.project, only=number) or {}).get(number)
        return found is not None and found.hears_adjust

    def _sent_to_the_builder(self, number: str, *, actor: str, said: str, bar: list[str],
                             vouched: bool) -> WriteResult:
        """`send_back`, answered in the words a resume's caller reads."""
        from beeverforge.product import adjust

        sent = self.send_back(number, actor=actor, instruction=said, criteria=bar,
                              vouched=vouched)
        if not sent.ok:
            return sent
        headline = adjust.headline(sent, instruction=said,
                                   language=getattr(self.project, "language", None))
        return WriteResult(ok=True, ref=sent.ref,
                           detail=" ".join(filter(None, [headline, sent.detail])))

    def _the_park_refused(self, number: str) -> WriteResult | None:
        """The engine's word on the card: parked on a person, and not on a question."""
        from beeverforge.product import parked
        from beeverforge.product.voice import parked_said

        lang = getattr(self.project, "language", None)
        found = parked.read(self.project, tracker=self._tracker(), only=number)
        if found is None:
            return WriteResult(ok=False, refusal=NOT_REFUSED, ref=f"#{number}",
                               detail=parked_said("unreadable", ref=number, language=lang))
        if number not in found:
            return WriteResult(ok=False, refusal=NOT_WAITING, ref=f"#{number}",
                               detail=parked_said("not_parked", ref=number, language=lang))
        if found[number].asks:
            # A DECISION PARK TAKES ONE OF ITS OPTIONS, never an instruction: a bare resume would
            # re-park on the same question after a whole pass (`view.act_job`)
            return WriteResult(ok=False, refusal=NOT_WAITING, ref=f"#{number}", detail=parked_said(
                "decision", ref=number, options=found[number].asks, language=lang))
        return None

    def resume_parked(self, number: str, *, actor: str, instruction: str = "",
                      criteria: list[str] | tuple[str, ...] = (),
                      vouched: bool = False) -> WriteResult:
        """Send a card whose work stopped and waits on a person back to work from the product page
        (#482): the instruction for the next attempt and/or the narrower criteria written on the
        card, then the job resumed.

        IN THIS ORDER, AND EACH STEP IS WHY THE NEXT IS SAFE:

            who may      a product admin, or a vouched operator (`may_resume_parked`);
            the park     the ENGINE's word that the job on this card is parked on a person, and
                         not on a question with its own options (`parked.read`);
            the bar      narrowed only where `correct_card` may move it — a card this role opened
                         from a request or a defect;
            the card     the instruction (`_with_the_instruction`) and the bar (`_with_the_bar`):
                         `resume` carries no text, and the resumed run reads the card again;
            the resume   `parked.resume`, through the seam every surface's resume crosses.

        THROUGH THE CARD'S DOOR (ADR-0055): `resumed`, whose act is the write and the resume. A
        resume refused after the card was written says both: what the person wrote stands, and
        what is left is to restart the work."""
        number = canonical_ref(number)
        said = (instruction or "").strip()
        bar = [str(c).strip() for c in criteria or () if str(c).strip()]
        refused = self._resume_refused(number, actor=actor, said=said, bar=bar, vouched=vouched)
        if refused is None and said and self._the_park_hears_adjust(number):
            # WORDS FOR THE BUILDER, AT A STOP THAT CAN HAND THEM OVER: a resume would only run
            # again the step that failed, and no builder would read them
            return self._sent_to_the_builder(number, actor=actor, said=said, bar=bar,
                                             vouched=vouched)
        refused = refused or self._the_park_refused(number)
        if refused is not None:
            return refused
        body = self._card_body(number)
        refused = self._the_body_refused(number, body, bar)
        if refused is not None:
            return refused
        return self._resumed_through_the_door(number, body or "", said=said, bar=bar,
                                              actor=actor)

    def the_instruction_refused(self, number: str, *, actor: str, instruction: str = "",
                                criteria: list[str] | tuple[str, ...] = (),
                                vouched: bool = False) -> WriteResult | None:
        """The refusals `write_the_instruction` would give before it writes anything — who may, and
        what was given — asked BEFORE a card is moved for it: a send-back a person is refused has
        moved nothing. None when none applies."""
        bar = [str(c).strip() for c in criteria or () if str(c).strip()]
        return self._resume_refused(canonical_ref(number), actor=actor,
                                    said=(instruction or "").strip(), bar=bar, vouched=vouched)

    def write_the_instruction(self, number: str, *, actor: str, instruction: str = "",
                              criteria: list[str] | tuple[str, ...] = (),
                              vouched: bool = False) -> WriteResult:
        """Write the instruction for the next attempt — and the narrower bar — on a card NO JOB
        HOLDS (T1), as the person's: "send back to work" on a card that is not started. The same
        who-may, the same limits and the same sections as `resume_parked`, written through the
        card's own `edited` door with one comment naming who wrote it; the caller then asks for
        it to be queued through the start doors. A changed card is what lifts a hold on an
        unchanged one (`endings.digest`)."""
        from beeverforge.lifecycle import CardEvent, transition
        from beeverforge.product.board import forget_board
        from beeverforge.product.voice import correction_refused, instructed_note

        number = canonical_ref(number)
        said = (instruction or "").strip()
        bar = [str(c).strip() for c in criteria or () if str(c).strip()]
        lang = getattr(self.project, "language", None)
        refused = self._resume_refused(number, actor=actor, said=said, bar=bar, vouched=vouched)
        if refused is not None:
            return refused
        body = self._card_body(number)
        refused = self._the_body_refused(number, body, bar)
        if refused is not None:
            return refused
        after = _with_the_bar(body or "", bar, alone=True)[0] if bar else body or ""
        after = _with_the_instruction(after, said) if said else after

        def act() -> WriteResult | None:
            try:
                card_text.write(self._tracker(), f"#{number}", body or "", after)
            except Exception as exc:  # a press must not see a traceback
                return _could_not(correction_refused("failed", number=number, language=lang),
                                  act=f"write the next attempt on #{number}", cause=exc,
                                  ref=f"#{number}")
            forget_board(getattr(self.project, "name", ""))
            return None

        moved = transition(self.project, f"#{number}", CardEvent.EDITED, by=actor,
                           why=" ".join(said.split())[:280],
                           facts={"note": instructed_note(who=actor, language=lang)}, act=act,
                           tracker=self._tracker())
        if isinstance(moved.answer, WriteResult):
            return moved.answer
        if moved.refused:
            return _the_door_said(moved, ref=f"#{number}")
        return WriteResult(ok=True, ref=f"#{number}")

    def _the_body_refused(self, number: str, body: str | None,
                          bar: list[str]) -> WriteResult | None:
        """The card as the tracker holds it: readable, and narrowed only where its bar may move."""
        from beeverforge.product.voice import parked_said

        lang = getattr(self.project, "language", None)
        if body is None:
            return WriteResult(ok=False, refusal=NOT_FOUND, ref=f"#{number}",
                               detail=parked_said("not_found", ref=number, language=lang))
        if bar and not may_narrow(body):
            return WriteResult(ok=False, refusal=NOT_VALID, ref=f"#{number}",
                               detail=parked_said("bar", ref=number, language=lang))
        return None

    def _resumed_through_the_door(self, number: str, body: str, *, said: str, bar: list[str],
                                  actor: str) -> WriteResult:
        """`resumed` through the card's door (ADR-0055), whose act writes the card and resumes."""
        from beeverforge.lifecycle import CardEvent, transition
        from beeverforge.product.voice import parked_note, parked_said

        lang = getattr(self.project, "language", None)
        moved = transition(self.project, f"#{number}", CardEvent.RESUMED,
                           by=actor, why=" ".join(said.split())[:280],
                           facts={"gate": "park", "note": parked_note(who=actor, language=lang)},
                           act=lambda: self._written_and_resumed(number, body, said=said, bar=bar,
                                                                 actor=actor),
                           tracker=self._tracker())
        if isinstance(moved.answer, WriteResult):
            return moved.answer
        if moved.refused:
            return _the_door_said(moved, ref=f"#{number}")
        return WriteResult(ok=True, ref=f"#{number}",
                           detail=parked_said("sent", ref=number, language=lang))

    def _written_and_resumed(self, number: str, body: str, *, said: str, bar: list[str],
                             actor: str) -> WriteResult | None:
        """The door's act (#482): the card, then the resume. Its refusal is the person's answer,
        and nothing is recorded."""
        from beeverforge.product import parked
        from beeverforge.product.board import forget_board
        from beeverforge.product.voice import correction_refused

        lang = getattr(self.project, "language", None)
        after = _with_the_bar(body, bar, alone=True)[0] if bar else body
        after = _with_the_instruction(after, said) if said else after
        try:
            card_text.write(self._tracker(), f"#{number}", body, after)
        except Exception as exc:  # a press must not see a traceback
            return _could_not(correction_refused("failed", number=number, language=lang),
                              act=f"write the next attempt on #{number}", cause=exc,
                              ref=f"#{number}")
        forget_board(getattr(self.project, "name", ""))     # what we cached is now wrong
        why = parked.resume(self.project, number, by=actor)
        return _resume_not_sent(number, why, language=lang) if why else None

    # ---- "that's it": the requester accepts the change they tried (#448 slice 3) ---------------

    def prepare_acceptance(self, number: str, *, actor: str, language: str | None = None):
        """What the conversation stages when a person says the change that waits on them is right
        — an `accept.Prepared`: the head they tried, and whether the yes puts the change in, or the
        sentence to say instead (#448 slice 3).

        READ-ONLY, like `prepare_adjustment`, and in its order — who may, then the engine's gate,
        then what was tried — so nothing is staged that the yes could not record. No model is
        spent: the yes is the person's word, recorded as said."""
        from beeverforge.product import accept, adjust
        from beeverforge.product.voice import accept_change_said

        number = canonical_ref(number)
        lang = language or getattr(self.project, "language", None)
        if not self.may_send_back(number, actor):
            return accept.Prepared(said=accept_change_said("not_yours", ref=number,
                                                           language=lang,
                                                           approvers=approvers_of(self.project)))
        gate = adjust.gate_of(self.project, number)
        if gate.why in accept.NOTHING_TO_ACCEPT:
            return accept.Prepared(said=accept_change_said(gate.why, ref=number, language=lang))
        tried = accept.tried(self.project, number, gate.pr_url)
        if tried.why:
            return accept.Prepared(said=accept_change_said(tried.why, ref=number, language=lang))
        return accept.Prepared(ok=True, head=tried.head, pr_url=gate.pr_url,
                               merges=self._the_yes_merges(gate, tried))

    @staticmethod
    def _the_yes_merges(gate, tried) -> bool:
        """THE THREE CONDITIONS, in one place (#448 slice 3): the job says the look is all that
        holds its merge (`Gate.look_only`, which it publishes only while the reading standing now
        admits it), the gate can hear an answer, and the forge says the pull request still points
        at the head the person tried. Anything less records the yes for a person to see."""
        from beeverforge.product.adjust import DEAF

        return bool(gate.look_only and gate.why != DEAF and tried.at_head is True)

    def accept_change(self, number: str, *, actor: str, head: str = "", pr_url: str = "",
                      where: str = "", vouched: bool = False) -> WriteResult:
        """Record that the change on this card, as its requester tried it, is what they asked for —
        and, when the look is all that holds its merge, give the gate the `merge` (#448 slice 3).
        The hand behind the conversation's yes and the card's own control.

        IN THIS ORDER, AND EACH STEP IS WHY THE NEXT IS SAFE:

            who may      `may_send_back` — the requester, a product admin, a vouched operator;
            the gate     the ENGINE's answer for this card: a person is asked, no pass running;
            the head     what the preview was BUILT from for the pull request the gate names, and
                         the one staged (`head`) when there is one: a preview rebuilt in between
                         is a change the yes never saw. A pull request that moved past it refuses;
            the record   one `card_accepted` row (`accept.record`) — refused by name when it did
                         not land, and nothing after it runs;
            the note     on the card, saying who, on which head, and whether it is going in;
            the merge    only on `_the_yes_merges`, through the seam every answer crosses.

        THROUGH THE CARD'S DOOR (#448 slice 6, ADR-0055 amended 2026-10-05): `accepted`, whose act
        is the record — the engine's half of the decision, written between the door's `allowed`
        and its own record — and whose comment is the note. The merge the yes gives follows the
        transition, so the card's record holds the acceptance before the job can merge on it.

        A note that failed is reported on a SUCCESS (`close_card`'s rule), never as a failure of
        the acceptance that landed."""
        from beeverforge.adapters.board_db import now_iso
        from beeverforge.product import accept, adjust
        from beeverforge.product.voice import accept_change_said, change_accepted_note

        number = canonical_ref(number)
        lang = getattr(self.project, "language", None)

        def refused(why: str) -> WriteResult:
            return _the_gate_said(why, ref=f"#{number}",
                                  detail=accept_change_said(why, ref=number, language=lang,
                                                            approvers=approvers_of(self.project)))

        if not self.may_send_back(number, actor, vouched=vouched):
            return refused("not_yours")
        gate = adjust.gate_of(self.project, number)
        if gate.why in accept.NOTHING_TO_ACCEPT:
            return refused(gate.why)
        if pr_url and gate.pr_url and pr_url != gate.pr_url:
            return refused(accept.MOVED)        # another pull request since it was staged
        tried = accept.tried(self.project, number, gate.pr_url)
        if tried.why:
            return refused(tried.why)
        if head and head != tried.head:
            return refused(accept.MOVED)        # the preview was rebuilt since it was staged
        from beeverforge.lifecycle import CardEvent, transition

        merges = self._the_yes_merges(gate, tried)

        def write() -> WriteResult | None:
            """The acceptance, recorded between the door's `allowed` and its record."""
            if not accept.record(getattr(self.project, "name", "") or "", accept.Acceptance(
                    card=number, pr_url=gate.pr_url, head=tried.head, by=actor, at=now_iso(),
                    where=where)):
                return refused(accept.UNRECORDED)
            return None

        moved = transition(self.project, f"#{number}", CardEvent.ACCEPTED, by=actor,
                           facts={"gate": "merge", "pr_url": gate.pr_url, "head": tried.head,
                                  "note": change_accepted_note(
                                      by=actor, head=tried.head, pr_url=gate.pr_url,
                                      merging=merges, language=lang, agent_name=self._name())},
                           act=write, tracker=self._tracker())
        if moved.answer is not None:
            return moved.answer
        if moved.refused:
            return _the_door_said(moved, ref=f"#{number}")
        merging, unmerged = False, ""
        if merges:
            unmerged = accept.merge(self.project, number, by=actor)
            merging = not unmerged
        residue = ""
        if moved.outcome("comment").startswith("failed"):
            log.warning("BEEVERFORGE_PRODUCT_ACCEPT_UNNOTED card=#%s (%s) — the acceptance was "
                        "recorded and the card does not say so", number, moved.outcome("comment"))
            residue = accept_change_said("unnoted", ref=number, language=lang)
        log.info("BEEVERFORGE_PRODUCT_ACCEPTED card=#%s by=%s head=%s merging=%s unmerged=%s",
                 number, actor, tried.head[:12], merging, unmerged)
        return accept.Accepted(ok=True, ref=f"#{number}", detail=residue, head=tried.head,
                               merging=merging, unmerged=unmerged)

    def accept_view(self, number: str, *, actor: str, vouched: bool = False) -> dict:
        """What the card's "this is it" control needs on the product view (#448 slice 3): whether
        it is offered to THIS person, the head they would accept, and the words — or, when the
        change waits on them and there is nothing to accept yet, why. `{"offered": False}` and
        nothing else when nobody is asked anything.

        ASKED ONLY OF A CARD THE FACTORY HAS TAKEN UP AND NOT FINISHED (the caller's column), like
        `adjust_view`. The forge is asked through the preview's minute of cache: the row asks it
        fresh at the yes."""
        from beeverforge.product import accept, adjust
        from beeverforge.product.voice import accept_change_controls, accept_change_said

        number = canonical_ref(number)
        lang = getattr(self.project, "language", None)
        if not self.may_send_back(number, actor, vouched=vouched):
            return {"offered": False}
        gate = adjust.gate_of(self.project, number)
        if gate.why in accept.NOTHING_TO_ACCEPT:
            return {"offered": False}
        tried = accept.tried(self.project, number, gate.pr_url, fresh=False)
        if tried.why:
            return {"offered": False,
                    "note": accept_change_said(tried.why, ref=number, language=lang)}
        return {"offered": True, "head": tried.head,
                "words": accept_change_controls(merges=self._the_yes_merges(gate, tried),
                                                language=lang)}

    def align_card(self, number: str, *, requirement: int, actor: str) -> WriteResult:
        """Make a card execute the requirement it should — citation AND what it must satisfy.

        THE HALF `refine` CANNOT DO. `refine` exists to unblock a card with nothing testable on it,
        and it correctly refuses one that already says when it would be done ("o #516 já dizia
        quando estaria pronto — não mexi"). So a change carried by a NEW requirement had no way of
        reaching cards written against the old text.

        THIS COSTS A MODEL CALL AND CHANGES WHAT GETS BUILT, which is why it is separated from
        `repoint_orphans` and why the channel stages a confirmation before calling it. Re-deriving
        criteria is a judgement; re-pointing a citation is not.

        The body is edited SECTION BY SECTION rather than re-rendered: a card is not only what this
        platform wrote into it — #288 predates every requirement and was typed by a person, and
        others carry a refinement or an argument in the description.
        """
        # THE REF IS THE PROVIDER'S OPAQUE STRING (C-05). Normalised here rather than
        # trusted, because the callers are a chat entry and a board read: `#412`, `412`
        # and a stray space are the same card, and `t.number == number` is an identity
        # test that fails silently on the difference.
        number = canonical_ref(number)
        from beeverforge.product.role import IssueDraft
        from beeverforge.product.voice import (
            align_note,
            card_said,
            criteria_counted,
            requirement_not_found,
        )

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        if not ctx.available:
            return self._cannot_see_the_product()
        if not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        req = ctx.corpus.by_number(requirement)
        if req is None:
            return WriteResult(ok=False, detail=requirement_not_found(number=requirement,
                                                                      language=lang),
                               refusal=NOT_FOUND)
        if not req.is_promise:
            # Aligning onto a retired text is the very defect this method repairs, performed on
            # purpose — and the printed rule on the card would then order the old promise built.
            # Aligning onto a text nobody has agreed to is the same act one step earlier: the card
            # would carry criteria derived from a proposal, under a rule saying nothing may go
            # beyond it, while the client may still say no. `break_down` refuses both.
            return WriteResult(ok=False, detail=_not_a_promise(requirement, req, language=lang),
                               refusal=NOT_VALID)

        refusal, card = self._what_an_align_meets(number, language=lang)
        if refusal is not None:
            return refusal

        from beeverforge.product import new_text

        # A CARD OF AN EARLIER TEXT OF THIS REQUIREMENT IS WRITTEN AGAIN WHOLE: what it is for came
        # from that text too
        earlier = new_text.is_held(card.body or "")
        sandbox, ws = self._workspace()
        answer = self._role().ask_json(
            sandbox=sandbox, workspace=ws, phase="product_align",
            # the SAME schema `refine` writes criteria against — one shape for "what must be true
            # about a card", so the two cannot drift into producing different-looking cards
            # in English, like every instruction to the role (#535) — see `refine`
            prompt=(f"This card was written from another text and has to execute the requirement "
                    f"below instead. Rewrite what has to be true for it to count as done, at the "
                    f"level of the PRODUCT and ONLY from this requirement: nothing may go in that "
                    f"the requirement does not ask for, and what it changed from the earlier text "
                    f"has to show. The platform renames the REQ prefix of the card's title "
                    f"itself: never ask about the title.\n\n"
                    f"## Requirement REQ-{req.number:04d} — {req.title}\n\n{req.body}\n\n"
                    f"## Card #{card.number} — {card.title}\n\n{card.body}\n\n"
                    + self._REFINE_SCHEMA
                    + ('\nAdd `"objective": str`: what the card is for, from this requirement '
                       'alone. The one on the card is from an earlier text of it.'
                       if earlier else "")))
        criteria = (answer or {}).get("criteria") or []
        if not isinstance(answer, dict) or not criteria:
            return WriteResult(ok=False, refusal=NOT_REFUSED, ref=f"#{number}",
                               detail=card_said("no_criteria_from", requirement=requirement,
                                                language=lang))
        # the role's words, with its paths as the card's repository reads them (journey 0, #640)
        answer = _in_repository_terms(self, answer, self._repository_of_card(number))
        criteria = answer.get("criteria") or criteria

        # `issue_body` renders it, as it rendered the card in the first place. The draft carries
        # only what the rewritten sections need: everything else in the card — its objective,
        # what somebody added by hand — is left exactly where it is.
        #
        # THE EXCLUSIONS TRAVEL WITH THE CRITERIA. The model is asked for `out_of_scope` by the
        # same schema (`_REFINE_SCHEMA`) and the answer used to be dropped, so an aligned card came
        # out carrying the RETIRED requirement's exclusions under a Source line ordering the
        # executor not to go beyond the new one — one new set and one stale one, which is the
        # defect this method exists to repair.
        #
        # EVERY SECTION THE PLATFORM WRITES ONTO A CARD IS NAMED HERE, and one left off the list is
        # one the alignment keeps from the retired text. `refine` writes a third — the open
        # questions, closing with the line attributing the criteria to what the card already
        # described — and `issue_body` renders no such section, so both go: what was
        # unresolved about the OLD text is not unresolved about this one, and the attribution stops
        # being true the moment the criteria are re-derived. The questions THIS pass could not
        # answer go in the comment (`voice.align_note`), where nothing orders an executor to meet
        # them.
        canonical = issue_body(IssueDraft(acceptance_criteria=criteria,
                                          out_of_scope=answer.get("out_of_scope") or [],
                                          cites=requirement),
                               requirement_path=self._requirement_path(req),
                               docs_repo=ctx.link.docs_repo, docs_url=self._docs_url(),
                               commit=ctx.docs_commit)
        # BY THE CANONICAL NAME, which is what reaches the second name too: `_section_re` expands
        # every heading through `_ALSO_CALLED`, and that expansion is one-way. Named as "Em
        # aberto" — as this was until #160 — the strip matched only the Portuguese spelling, so a
        # card refined AFTER the headings were canonicalised kept the retired text's open
        # questions under a Source line ordering the executor to meet the new requirement.
        body = _rewritten(card.body, canonical,
                          ("Acceptance criteria", "Out of scope", "Open questions", "Source"))
        if earlier:
            objective = str(answer.get("objective") or "").strip()
            body = new_text.lifted(proofs_follow_their_criteria(card.body or "", _with_section(
                body, "Objective", f"## Objective\n\n{objective}" if objective else "")))

        # TWO WRITES, TWO OUTCOMES — the discipline `close_card` states and these two siblings did
        # not copy. Sharing one `try` reports a landed rewrite as a total failure whenever the note
        # that explains it fails afterwards, and the admin is told the card still executes the old
        # text while its criteria have in fact already been replaced.
        tracker = self._tracker()
        try:
            card_text.write(tracker, f"#{number}", card.body or "", body)
        except Exception as exc:  # noqa: BLE001
            return _could_not(card_said("align_failed", number=number, language=lang),
                              act=f"align #{number} to REQ-{requirement:04d}", cause=exc,
                              ref=f"#{number}")
        from beeverforge.product.board import forget_board

        forget_board(getattr(self.project, "name", ""))
        detail = criteria_counted(len(criteria), language=lang)
        retitled = self._follow_the_requirement(tracker, card, requirement)
        if retitled[0]:
            # The prompt shows the OLD title, so the model may ask whether it should cite the new
            # number — the platform has just done that and the note says so: asking too is noise.
            # ONLY A QUESTION ABOUT THE TITLE: the card's body still cites the old requirement, so
            # a question on what changed names the old number too, and it must reach the card. What
            # is left out is named in the log, never dropped without a trace.
            old = re.compile(rf"REQ-0*{int(retitled[0][4:])}\b", re.IGNORECASE)
            kept, moot = [], []
            for q in answer.get("questions") or ():
                about_the_title = old.search(str(q)) and _TITLE_WORDS.search(str(q))
                (moot if about_the_title else kept).append(q)
            if moot:
                log.info("BEEVERFORGE_PRODUCT_ALIGN_TITLE_QUESTION_LEFT_OUT card=#%s "
                         "questions=%r — the platform renamed %s to %s itself", number, moot,
                         *retitled)
            answer["questions"] = kept
        # WHAT THE CARD STILL SAYS, so a question is asked once: the comments only. `_rewritten`
        # always drops the Open questions section, so a question whose only copy was there is
        # listed in the note — counting it "still open, above" would let it vanish from the card.
        # A thread that cannot be read (an exception, or `None` by the port's contract) is not an
        # empty one: the questions are posted as before and the log says why.
        try:
            thread = tracker.comments(f"#{number}")
            if thread is None:
                raise RuntimeError("the tracker answered None: the thread could not be read")
            earlier = [c.body for c in thread]
        except Exception as exc:  # noqa: BLE001 — an unread thread repeats, it never blocks
            log.info("BEEVERFORGE_PRODUCT_ALIGN_THREAD_UNREAD card=#%s (%s) — its open questions "
                     "are listed again, the earlier ones could not be read", number, exc)
            earlier = []
        try:
            tracker.comment(f"#{number}", align_note(
                requirement=requirement, questions=answer.get("questions") or (), language=lang,
                agent_name=self._name(), retitled=retitled,
                written=earlier))
        except Exception as exc:  # noqa: BLE001 — the card was rewritten; the note explains it
            log.warning("BEEVERFORGE_PRODUCT_ALIGN_UNEXPLAINED card=#%s requirement=%s (%s) — the "
                        "criteria were replaced and nothing on the card says so", number,
                        requirement, exc)
            detail = card_said("align_unnoted", number=number, language=lang)
        return WriteResult(ok=True, ref=f"#{number}", detail=detail)

    def _follow_the_requirement(self, tracker, card, requirement: int) -> tuple[str, str]:
        """An OPEN card's `REQ-NNNN` title prefix moved to the requirement it now carries out
        (#996) — `(old, new)`, or `("", "")` when nothing changed: a closed card keeps its
        title, a title with no such prefix has nothing to move, and a tracker that cannot rename
        leaves the card as it is."""
        found = _TITLE_PREFIX_RE.match(card.title or "")
        rename = TRACKER.ask(tracker, "update_title")
        new = f"REQ-{requirement:04d}"
        # THE NUMBER, NOT THE TEXT: `REQ-4` and `REQ-0004` are the same requirement
        if (card.state == "closed" or not found or rename is None
                or int(found[1][4:]) == requirement):
            return "", ""
        try:
            rename(f"#{card.number}", card.title[:found.start(1)] + new + card.title[found.end(1):])
        except Exception as exc:  # noqa: BLE001 — the criteria were rewritten; the title is a courtesy
            log.warning("BEEVERFORGE_PRODUCT_ALIGN_TITLE card=#%s (%s) — the title still cites %s",
                        card.number, exc, found[1])
            return "", ""
        return found[1], new

    def orphaned_cards(self) -> list[tuple[str, int, int]]:
        """`(card, the requirement it cites, the promise it should cite)` — read-only, no model.

        WHAT A REPLACEMENT LEAVES BEHIND. REQ-0004 was agreed, became fourteen cards, and was then
        replaced by REQ-0006; the cards kept citing the retired text, pinned to its file and its
        commit, under the printed rule that nothing in them may go beyond that requirement. Follow
        the rule and you build the old promise.

        Deterministic on purpose: the successor is written in the corpus, so naming it needs no
        judgement and costs nothing — which is what makes the repair something the platform may
        perform on its own."""
        return [(card.number, cited, successor) for card, cited, successor in self._orphans()]

    def repoint_orphans(self, *, actor: str = "") -> list[WriteResult]:
        """Re-point every orphan's citation at the promise that replaced it. One result per card.

        WHAT IT DELIBERATELY DOES NOT DO IS THE POINT: the criteria are left exactly as they are.
        Re-deriving them spends money and changes what gets BUILT, and that is a decision somebody
        makes (`align_card`, staged behind a confirmation). Re-pointing a citation is bookkeeping
        the platform owes for a supersession it performed itself — so the comment says plainly that
        the criteria below it were written against the older text and nobody has revisited them.

        NOT GATED, AND `actor` DEFAULTS TO NOBODY, because this must be able to run unattended: an
        orphan discovered on a Sunday is a card somebody may pick up on Monday and build wrong. It
        is safe to leave ungated precisely because it decides nothing — it repairs a pointer the
        platform wrote and that the platform can prove is stale.

        THE EXCEPTION IS DECLARED, NOT ASSUMED. This is the only write in this module with no human
        anywhere — not in the module, not one layer up in the channel — so it is named in the
        AUTHORITY block at the top of this file, beside the three whose yes lives in the
        conversation. An exemption argued only in the method that takes it reads exactly like an
        omission nobody noticed, which is the mistake the tracker contract avoids by declaring
        `link_child` and `children_of` where the rule itself is written.

        THE BOUNDARY, and it is the whole of the argument above:

            it may change WHICH REQUIREMENT A CARD CITES — and nothing else on the card
            it may aim only at the successor THE CORPUS NAMES — never at a text it chose
            it takes NO card and NO requirement from its caller — `actor` is all it accepts

        Widen any of the three and this stops being bookkeeping and becomes a decision taken in a
        client's name with nobody asked. `tests/test_card_maintenance.py` fails if it does.

        IDEMPOTENT BY CONSTRUCTION rather than by a guard: a card citing a live requirement is not
        an orphan, so the second run has nothing to find.
        """
        from beeverforge.product.voice import card_said, repoint_note

        lang = getattr(self.project, "language", None)
        ctx = self.context()
        tracker = None            # built only if there is something to write
        results: list[WriteResult] = []
        for card, cited, successor in self._orphans():
            req = ctx.corpus.by_number(successor)
            body = _with_section(card.body, "Source", self._source_section(req))
            if body == card.body:
                continue
            tracker = tracker or self._tracker()
            try:
                card_text.write(tracker, f"#{card.number}", card.body or "", body)
            except Exception as exc:  # noqa: BLE001 — one card must not lose the others
                results.append(_could_not(
                    card_said("repoint_failed", number=card.number, language=lang),
                    act=f"repoint #{card.number} to REQ-{successor:04d}", cause=exc,
                    ref=f"#{card.number}"))
                continue
            try:
                tracker.comment(f"#{card.number}",
                                repoint_note(cited=cited, successor=successor, actor=actor,
                                             language=lang, agent_name=self._name()))
            except Exception as exc:  # noqa: BLE001 — the citation moved; the warning did not
                # SEPARATE FROM THE BODY WRITE, and here the cost of conflating them is permanent:
                # the card has stopped being an orphan, so no later sweep comes back for the
                # sentence saying its criteria were written against the older text. Reporting the
                # whole card as failed on top of that would hide the one repair that DID land.
                log.warning("BEEVERFORGE_PRODUCT_REPOINT_UNEXPLAINED card=#%s requirement=%s "
                            "(%s) — "
                            ""
                            "the "
                            "citation moved and nothing on the card warns that what it asks for "
                            "was written against the replaced text", card.number, successor, exc)
            results.append(WriteResult(ok=True, ref=f"#{card.number}",
                                       detail=card_said("repointed", requirement=successor,
                                                        language=lang)))
        if results:
            from beeverforge.product.board import forget_board

            forget_board(getattr(self.project, "name", ""))
        return results

    def _orphans(self) -> list[tuple[object, int, int]]:
        """`(ticket, cited, successor)` — the ONE reading both public operations stand on.

        Kept together so the list a person is shown and the repair that runs can never disagree
        about what an orphan is. An unreadable corpus or board yields nothing rather than a guess:
        both already report themselves through their own seam."""
        ctx = self.context()
        if not ctx.available:
            return []
        tickets, error = self._read_board(whole=True)
        if error:
            return []
        out: list[tuple[object, int, int]] = []
        for card in sorted(tickets, key=lambda t: ref_sort_key(t.number)):
            if card.state != "open":
                continue          # a closed card executes nothing; rewriting it is noise
            if filed_by_the_product_role(card.body) == "defect":
                # A DEFECT RESTORES A PROMISE; IT DOES NOT EXECUTE ONE. Its citation is read now
                # (#265: a defect is a card of its requirement's preview), and the repair below
                # writes a REQUIREMENT card's Source over whatever it rewrites — so a defect is left
                # exactly as the repair has always left it: untouched.
                continue
            cited = _cited_requirement(card.body)
            if cited is None:
                continue
            req = ctx.corpus.by_number(cited)
            if req is None or req.is_live:
                continue
            successor = _successor(ctx.corpus, cited)
            if successor is None or successor == cited:
                # abandoned, a chain that leads nowhere, or a replacement still waiting for a yes —
                # in all three there is nothing anybody has agreed to point this card at
                continue
            out.append((card, cited, successor))
        return out

    def _source_section(self, requirement) -> str:
        """The `## Source` block citing `requirement`, rendered by the SAME function that writes a
        card in the first place.

        `issue_body` is handed a draft with nothing else in it because nothing else is taken from
        the render. A private copy of this wording would be the second renderer of one artefact,
        which is how this repo's formats drift apart."""
        from beeverforge.product.role import IssueDraft

        ctx = self.context()
        return _section_of(issue_body(IssueDraft(cites=requirement.number),
                                      requirement_path=self._requirement_path(requirement),
                                      docs_repo=ctx.link.docs_repo, docs_url=self._docs_url(),
                                      commit=ctx.docs_commit),
                           "Source")


#: `REQ-0004` — the citation, read only from where a citation MEANS something (see below).
_CITES_RE = re.compile(r"REQ-(\d{4})")


#: Every heading THIS PLATFORM has written over one section of a card. `issue_body` names the
#: criteria in English — the executor reads that body — and `refine` names them in pt-BR
#: (`_with_criteria`, written for the client who reads the same card), so a card that has been
#: through both carries whichever came last.
#:
#: Surgery that recognises one name does not replace the other: it ADDS a second, contradictory set
#: of criteria under a comment saying the previous text was substituted, and whoever picks the card
#: up builds the older promise — the exact defect `align_card` exists to repair, performed by
#: `align_card`. One section, one identity, whatever it was called on the day it was written.
#:
#: EVERY SECTION WRITTEN UNDER TWO NAMES BELONGS HERE, not the one the defect was found on. The
#: exclusions are the same trap one section down — `issue_body` calls them "Out of scope" and
#: `_with_criteria` calls them "Fora de escopo" — and they are read by the same executor, under the
#: same rule that nothing may go beyond the requirement.
#: EVERY NAME EVER MINTED STAYS READABLE. `_with_criteria` stopped writing the Portuguese three
#: (#160) — one section, one identity — but cards written before that are on real boards now, and
#: a reader that stops recognising them silently reads an empty section and re-adds one.
_ALSO_CALLED: dict[str, tuple[str, ...]] = {
    "acceptance criteria": ("Critérios de aceite", "Criterios de aceite"),
    "out of scope": ("Fora de escopo",),
    "open questions": ("Em aberto",),
    # THE SECTION A CORRECTION REWRITES, IN EVERY LANGUAGE A CARD IS WRITTEN IN (#429): the card
    # templates ship per language, and a card written in Portuguese before or after is one card
    "what was asked": ("O que foi pedido",),
    "what is happening": ("O que está acontecendo",),
}


def _section_re(heading: str) -> re.Pattern[str]:
    """One `## Heading` block, heading included, up to the next heading or the end.

    Case-insensitive because a card is a document people edit; the same tolerance `corpus._field_re`
    extends to a hand-written status line, and for the same reason. Every name the platform has
    used for that section matches (`_ALSO_CALLED`)."""
    names = "|".join(re.escape(name) for name
                     in (heading, *_ALSO_CALLED.get(heading.strip().lower(), ())))
    return re.compile(rf"^##\s+(?:{names})\s*$.*?(?=^##\s|\Z)",
                      re.MULTILINE | re.DOTALL | re.IGNORECASE)


def _section_of(text: str, heading: str) -> str:
    """That section verbatim, or "" when the document has none."""
    m = _section_re(heading).search(text or "")
    return m.group(0).rstrip() if m else ""


def _with_section(body: str, heading: str, section: str) -> str:
    """`body` with its `## heading` replaced by `section`, added when it has none.

    SURGERY, NEVER A RE-RENDER. A card carries more than this platform put in it: somebody refined
    it, somebody argued in the description, and the oldest ones were typed by a person before any
    requirement existed. Rebuilding the whole body from a template to change one section would take
    all of that away — and an agent that silently replaces what people wrote teaches them to
    distrust everything it touches (`_with_criteria` states the same rule for the same reason)."""
    if not section:
        return body
    text = body or ""
    section = section.rstrip()
    found = list(_section_re(heading).finditer(text))
    if found:
        # EVERY block of this section is consumed and only the first is written back: a card that
        # already carries two (one under each name the platform has used for it) must not come out
        # of a replacement still carrying a stale one. EVERY BYTE AROUND THEM STAYS (the live check
        # of 2026-12-15: correcting a card's split ended it with a newline it was not written with)
        # — the blank lines a block ended with are the seam to what follows it, and the last
        # block's are the card's own ending.
        out, at = [], 0
        for n, match in enumerate(found):
            block = match.group(0)
            out.append(text[at:match.start()])
            if n == 0:
                out.append(section + block[len(block.rstrip()):])
            at = match.end()
        out.append(text[at:])
        return "".join(out)
    # SOURCE IS THE LAST SECTION A CARD CARRIES — `issue_body` puts it there, and it ends with the
    # rule about not going beyond the requirement. Anything else being ADDED goes above it, so the
    # criteria never land underneath the sentence that closes the card. What is added is the
    # section and one blank line beside it; the card on either side stays as it was.
    anchor = _section_re("Source").search(text) if heading.lower() != "source" else None
    if anchor:
        before = text[:anchor.start()]
        stem = before.rstrip()
        return ((stem + "\n\n" if stem else "") + section + (before[len(stem):] or "\n\n")
                + text[anchor.start():])
    stem = text.rstrip()
    if not stem:
        return section + "\n"
    return stem + "\n\n" + section + text[len(stem):]


def _without_section(body: str, heading: str) -> str:
    """`body` with every `## heading` block taken out, under any name the platform gave it.

    EVERY block, not the first: a card that has been through both writers carries the section twice
    (`_ALSO_CALLED`), and removing one of the two leaves the reader the older half."""
    text = body or ""
    found = list(_section_re(heading).finditer(text))
    if not found:
        return body
    # EVERY OTHER BYTE AS IT WAS: a block goes with the blank lines it ended with, and the card's
    # own ending stays its ending when the block taken out was the last one
    starts = [0, *(m.end() for m in found[:-1])]
    kept = "".join(text[at:match.start()] for at, match in zip(starts, found, strict=True)) + (
        text[found[-1].end():])
    if found[-1].end() == len(text):
        last = found[-1].group(0)
        return kept.rstrip() + last[len(last.rstrip()):]
    return kept


#: The section that holds what a request asked for, or what a defect reports — the part of the card
#: `correct_card` replaces. AN IDENTITY, NOT A LITERAL (#429): the name here is the section's key,
#: and `_section_re` reads it under every name in `_ALSO_CALLED` — the card templates write it in
#: the conversation's language, so a correction finds it in whichever one the card was written in.
_WHAT_WAS_ASKED = {"request": "What was asked", "defect": "What is happening"}


def _correction_blocked_by(card) -> str:
    """Why a card cannot be corrected whatever its column: `closed`, `requirement` (it carries
    out one) or `board` (the role did not open it) — `""` when it can. One rule, asked by
    `correct_card` after the yes and by the engine before the question."""
    if card.state != "open":
        return "closed"
    kind = filed_by_the_product_role(card.body or "")
    return "" if kind in _WHAT_WAS_ASKED else "requirement" if kind == "requirement" else "board"


def may_narrow(body: str) -> bool:
    """Whether a parked card's bar may be narrowed from the product page (#482): only a card this
    role opened from a request or a defect — never one a person wrote, nor a requirement's copy.
    The one answer `parked_view`, `resume_parked` and the role's prompt share."""
    return filed_by_the_product_role(body) in _WHAT_WAS_ASKED

#: The sections `_with_criteria` appends when `refine` writes criteria from a card's own text.
_REFINED_FROM_THE_TEXT = ("Acceptance criteria", "Out of scope", "Open questions")


def _as_said(text: str) -> str:
    return " ".join((text or "").split())


def _corrected(body: str, kind: str, text: str) -> tuple[str, str, int | None]:
    """`(new body, the text it replaced, criteria removed)` — `None` when there were none to remove.

    SURGERY (`_with_section`): only the section that holds what was asked is replaced, and the
    sections a refine derived from it are removed. Everything else on the card stays as it was."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    heading = _WHAT_WAS_ASKED[kind]
    old = _section_of(body, heading)
    old_text = old.split("\n", 1)[1].strip() if "\n" in old else ""
    # THE CARD KEEPS THE NAME IT WAS WRITTEN WITH (#429): a correction to a Portuguese card
    # rewrites its `## O que foi pedido`, never renames the section into another language
    named = old.split("\n", 1)[0].lstrip("#").strip() if old else heading
    removed: int | None = None
    if any(_section_of(body, section) for section in _REFINED_FROM_THE_TEXT):
        removed = len(parse_ticket_body(id="", title="", body=body, repo="").acceptance_criteria)
        for section in _REFINED_FROM_THE_TEXT:
            body = _without_section(body, section)
    # THE OLD ONES GO FIRST: the new text may bring an out of scope of its own, and that one stays
    return _with_section(body, heading, f"## {named}\n\n{text.strip()}"), old_text, removed


def _without_its_bar(text: str) -> tuple[str, list[str]]:
    """`(text without its acceptance criteria, those criteria)`, for a text a person wrote whole."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    if not _section_of(text, "Acceptance criteria"):
        return text, []
    read = parse_ticket_body(id="", title="", body=text, repo="").acceptance_criteria
    return (_without_section(text, "Acceptance criteria").strip(),
            list(dict.fromkeys(" ".join(c.text.split()) for c in read)))


#: The sections `parts` rewrites whole, by the part's name (criteria go through `_with_the_bar`).
_PART_SECTIONS = {"objective": "Objective", "out_of_scope": "Out of scope"}

#: What the writer of a card found by reading, inside its objective (`product_tools._file`).
WHAT_EXISTS = "### What exists today, and where"


def _outside_code(text: str):
    """`(line, whether it is a heading that ends a part of a section)` for each line of `text`, its
    ending kept. A LINE OF A CODE BLOCK IS NEVER A HEADING: `# five titles` in a shell example ended
    the part there, and the rest of it stayed on the card after the part was replaced. WITH A BLOCK
    NOBODY CLOSED NO LINE IS SAID TO BE CODE (`_code_lines`)."""
    code = _code_lines(text) or set()
    for n, line in enumerate(text.splitlines(keepends=True)):
        yield line, n not in code and re.match(r"#{1,3}\s", line) is not None


def _code_lines(text: str) -> set[int] | None:
    """The lines of `text` in a code block, or None when a block is left open: which of its fences
    is the lone one is not known, so neither is what is code."""
    code: set[int] = set()
    since, closes = -1, None
    for n, line in enumerate(text.splitlines()):
        if closes is None:
            opens = re.match(r" {0,3}(`{3,}(?=[^`]*$)|~{3,})", line)
            if opens:
                since = n
                closes = re.compile(rf" {{0,3}}{opens.group(1)}{opens.group(1)[0]}*\s*$")
        elif closes.match(line):
            code.update(range(since, n + 1))
            closes = None
    return None if closes else code


def parts_not_told_apart(body: str, parts: dict, kind: str = "") -> bool:
    """Whether a correction of the objective ALONE, or of what exists today alone, cannot say where
    the other begins: a block left open above a heading, or the platform's own heading inside one.
    Every guess lost a text or doubled one on some card, unsaid; both parts given leave nothing to
    guess, and the refusal asks for them."""
    if bool(parts.get("objective")) == bool(parts.get("context")):
        return False
    said = _section_of(body, _as_the_builder_reads(body, "Objective", kind)).partition("\n")[2]
    code, lines = _code_lines(said), said.splitlines()
    if code is None:
        first = next(n for n, line in enumerate(lines) if re.match(r" {0,3}(`{3}|~{3})", line))
        return any(re.match(r"#{1,3}\s", line) for line in lines[first:])
    return any(lines[n].strip() == WHAT_EXISTS for n in code)


def what_exists_refused(text: object) -> list[str]:
    """Why `text` cannot be written as that part, `[]` when it can: a heading of its own level or
    above would end it early, and begin a part of the card no later correction of this one
    reaches. `## ` ENDS IT IN A CODE BLOCK TOO: a card's sections are read by that line alone
    (`parse._sections`, `_section_re`)."""
    return ["a line of `context` that starts with `#`, `##` or `###` begins another part of the "
            "card (`##` does in a code block too)"] if any(
                heads or re.match(r"##\s", line) or line.strip() == WHAT_EXISTS
                for line, heads in _outside_code(str(text or ""))) else []


def _what_exists(text: str) -> tuple[str, str]:
    """`(text without that part, what the part says)`; the same part written twice is one. Whatever
    ends its heading's line: a card edited on a forge's page comes back with other line endings."""
    rest: list[str] = []
    found: list[list[str]] = []
    into = rest
    for line, heading in _outside_code(text):
        if heading and line.strip() == WHAT_EXISTS:
            into = []
            found.append(into)
            continue
        if heading:
            into = rest
        into.append(line)
    said = dict.fromkeys("".join(part).strip() for part in found)
    return "".join(rest), "\n\n".join(s for s in said if s)


def _as_the_builder_reads(body: str, heading: str, kind: str = "") -> str:
    """The name, on this card, of the section the BUILDER is given as `heading`: the first one the
    ticket parser reads as it, under any name it knows (`parse.heading_read_as`). A correction found
    a section by the platform's own names alone (`_ALSO_CALLED`): on a card that says `## Objetivo`
    or `## Definition of done` it added a second section below, was told as done, and the builder
    was given the first. ONLY THAT ONE: real cards have an `## Acceptance` of its own after their
    criteria, and nothing here touches it. With none, a card of `kind` the classic pens wrote is
    asked in the section that holds what was asked."""
    from beeverforge.adapters.tracker.parse import heading_read_as

    return heading_read_as(body, heading.lower()) or (
        _WHAT_WAS_ASKED.get(kind, heading) if heading == "Objective" else heading)


def _with_what_the_builder_reads(body: str, name: str, section: str) -> str:
    """`body` with its section `name` (`_as_the_builder_reads`) replaced by `section`: the first,
    and NOTHING ELSE ON THE CARD GOES. A second section of the same meaning is what a person added,
    as often as an older half: taken out, what they wrote was lost and nobody was told. It stays,
    and the receipt names it (`parts_told`)."""
    found = _section_re(name).search(body or "")
    if not found:
        return _with_section(body, name, section)
    block = found.group(0)
    return (body[:found.start()] + section.rstrip() + block[len(block.rstrip()):]
            + body[found.end():])


def _the_parts(module, parts: dict | None, home) -> dict:
    """The parts of a card a correction gives, each as it is written: the ones given and no other,
    in the repository's terms. `{}` for a correction that gives none. RAISES `ValueError` for a
    `context` that would end its own part (`what_exists_refused`)."""
    for no in what_exists_refused((parts or {}).get("context")):
        raise ValueError(no)
    given: dict = {}
    for name, value in (parts or {}).items():
        if name == "criteria" and value:
            musts = _in_repository_terms(module, [" ".join(str(c["must"]).split())
                                                  for c in value], home)
            given[name] = [{"must": m, "proof": str(c["proof"]).strip()}
                           for m, c in zip(musts, value, strict=True)]
        elif name == "out_of_scope" and value is not None:
            given[name] = _in_repository_terms(module, [" ".join(str(o).split()) for o in value
                                                        if str(o).strip()], home)
        elif name in ("objective", "context") and str(value or "").strip():
            [given[name]] = _in_repository_terms(module, [str(value).strip()], home)
    return given


def _with_the_parts(body: str, parts: dict, kind: str = "", title: str = "") -> tuple[str, dict]:
    """`(new body, what each part that changed said before)`: the objective and the out of scope
    rewritten in their own sections, every other line as it was. WHAT WAS FOUND BY READING stays
    with the objective: it is what the builder is told exists, and no correction of what is wanted
    takes it away. It is a part of its own (`context`), REPLACED when it is given, alone or inside
    the new objective: put back beside the new one, the card told the builder both. A card of
    `kind` the classic pens wrote has no `Objective`: what was asked of it is its own section,
    rewritten there, and ONLY THE PARTS GIVEN CHANGE. As a new `text` it took the criteria and the
    out of scope away with it, which is the rule of a request said again. `title` is what the
    builder is given as the objective of a card with no such section, and stays it."""
    were: dict = {}
    for name, ours in _PART_SECTIONS.items():
        if name not in parts and not (name == "objective" and parts.get("context")):
            continue
        heading = _as_the_builder_reads(body, ours, kind)
        old = _section_of(body, heading)
        if not old and name == "out_of_scope" and not parts[name]:
            continue            # nothing is out of scope, and the card already says nothing of it
        named, _, said = old.partition("\n")
        said = said if old or name != "objective" else title
        kept = ""
        if name == "objective":
            said, existed = _what_exists(said)
            new, brought = _what_exists(parts.get(name, said))
            new, exists = new.strip(), parts.get("context") or brought or existed
            if _as_said(existed) != _as_said(exists):
                were["context"] = existed
            kept = f"\n\n{WHAT_EXISTS}\n\n{exists}" if exists else ""
        else:
            new = "\n".join(f"- {o}" for o in parts[name]) or "- nothing said"
        if _as_said(said) != _as_said(new):
            were[name] = said.strip()
        elif "context" not in were or name != "objective":
            continue
        body = _with_what_the_builder_reads(
            body, heading, f"## {named.lstrip('#').strip() or heading}\n\n{new}{kept}")
    return body, were


def card_with_parts(module, body: str, parts: dict, title: str = "") -> str:
    """`body` with `parts` in it (`ProductModule.correct_card`), for the one caller that writes a
    card in nobody's name: the Tech Lead, correcting a card that stopped, which leaves its own note
    on it. The same surgery, so a card reads the same whoever corrected it. RAISES `ValueError`,
    with why, when the card's front matter does not read or a part cannot be written as given."""
    from beeverforge.product.authoring import with_proves_with

    parts, kind = _the_parts(module, parts, ""), filed_by_the_product_role(body)
    if parts_not_told_apart(body, parts, kind):
        raise ValueError("a code block in its objective is left open, or quotes the heading of "
                         "what exists today, so where one part ends is not known: give `objective` "
                         "and `context` together, each whole")
    after, _were = _with_the_parts(body, parts, kind, title)
    if parts.get("criteria"):
        after, _old = _with_the_bar(after, [c["must"] for c in parts["criteria"]])
        after = with_proves_with(after, [c["proof"] for c in parts["criteria"]])
    return after


def also_on_it(before: str, after: str) -> list[str]:
    """The headings of what the card still says, AS IT SAID IT BEFORE, of a part this correction
    changed: a second section of the same meaning, or what a classic card was asked beside its
    objective, whichever of the two was not corrected. The builder is given them as they are
    written; unsaid, they went on saying the old rule on a card told as corrected. READ IN THE TWO
    TEXTS and never by which part was given: a section named by its place was told as left alone
    when it was the one rewritten. A correction that changed nothing names what the card says twice:
    it is where the old rule of whoever corrects it again is."""
    from beeverforge.adapters.tracker.parse import sections_read_as

    def said(body: str) -> list[tuple[str, str, str]]:
        found = sections_read_as(body)
        asked = _WHAT_WAS_ASKED.get(filed_by_the_product_role(body), "")
        named, _, text = _section_of(body, asked).partition("\n") if asked else ("", "", "")
        named = named.lstrip("#").strip()
        return found + ([("objective", named, text.strip())] if named and all(
            named != heading for _, heading, _ in found) else [])

    was, now = said(before), said(after)
    changed = {part for part, _, _ in set(was) ^ set(now)}
    if not changed:
        parts = [part for part, _, _ in now]
        return list(dict.fromkeys(h for n, (part, h, _) in enumerate(now) if part in parts[:n]))
    return list(dict.fromkeys(h for part, h, t in now if part in changed and (part, h, t) in was))


def parts_read(body: str, title: str = "") -> dict[str, str]:
    """Each part of a card, by its name, AS THE BUILDER READS IT in `body`."""
    from beeverforge.adapters.tracker.parse import front_matter_of, parse_ticket_body

    def part(body: str, heading: str) -> str:
        found = _section_of(body, _as_the_builder_reads(body, heading,
                                                        filed_by_the_product_role(body)))
        return found.partition("\n")[2] if found else title if heading == "Objective" else ""

    said, exists = _what_exists(part(body, "Objective"))
    bar = parse_ticket_body(id="", title="", body=body, repo="").acceptance_criteria
    return {"the objective": said, "the criteria": "\n".join(c.text for c in bar),
            HOW_PROVEN: "\n".join(str(p) for p in front_matter_of(body).get("proves_with") or ()),
            "what is out of scope": part(body, "Out of scope"),
            "what the builder is told exists today, and where (`context`)": exists}


#: The one part of a card that is the platform's own bookkeeping, and nobody's words.
HOW_PROVEN = "how each criterion is proven"


def parts_told(old: str, new: str, *, title: str = "", retitled: bool = False) -> str:
    """What a correction did to a card, read in the two texts AS THE BUILDER READS THEM, for the
    answer and the receipt: which parts changed and which were left. "It was corrected" alone hid
    that the builder was still told the old rule. `title` is the card's before the correction."""
    was, now = parts_read(old, title), parts_read(new, title)
    changed = [n for n in now if _as_said(was[n]) != _as_said(now[n])]
    left = [n for n in now if n not in changed and now[n].strip()]
    changed = (["the title"] if retitled else []) + changed
    also = ", ".join(f"`{heading}`" for heading in also_on_it(old, new))
    also = (f" Also on it, not changed, and the builder is given it as it is written: {also}."
            if also else "")
    if not changed:
        return f"already said that: nothing on it changed.{also}"
    return f"was corrected. Changed on it: {', '.join(changed)}." + (
        f" Left as it was: {', '.join(left)}." if left else "") + also


def _with_the_bar(body: str, criteria: list[str], *,
                  alone: bool = False) -> tuple[str, list[str]]:
    """`(new body, the criteria it had)` — the acceptance criteria replaced by `criteria` (#448).

    SURGERY, like `_corrected`: one section, every other line as it was. THE CARD KEEPS THE NAME
    IT WAS WRITTEN WITH (#429) — a Portuguese card's `## Critérios de aceite` is rewritten under
    that heading — and a card with none gains the identity's own (`_with_criteria`, #160), above
    its Source line. What it said before is read by the parser the pickup gate reads with, so the
    "before" a note keeps is the list the last pass was judged against.

    EACH CRITERION THE CARD HOLDS IS WRITTEN AS IT WROTE IT (`_bar_lines`), and a new one with the
    card's `[ ]` — or with none, on a card written with no box.

    CRITERIA GIVEN ANEW ARE THOSE OF THE TEXT THAT STANDS: a card held because it was written from
    an earlier one of its requirement is let go (`new_text.lifted`).

    `alone`: no other section under one of the platform's own two names stays (`_with_section`) —
    for a door that sends the card to work and tells nobody what else is on it."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body, written_criteria
    from beeverforge.product.new_text import lifted

    before = [c.text for c in parse_ticket_body(id="", title="", body=body or "",
                                                repo="").acceptance_criteria]
    read_as = _as_the_builder_reads(body, "Acceptance criteria")
    old = _section_of(body, read_as)
    named = old.split("\n", 1)[0].lstrip("#").strip() if old else read_as
    boxed = any(c.box for c in written_criteria(old))
    listed = _bar_lines(old, criteria, box="[ ]" if boxed else "")
    ours = ("Acceptance criteria", *_ALSO_CALLED["acceptance criteria"])
    if alone and read_as.lower() in {name.lower() for name in ours}:
        return _with_section(lifted(body), ours[0], f"## {named}\n\n{listed}"), before
    return _with_what_the_builder_reads(lifted(body), read_as, f"## {named}\n\n{listed}"), before


#: A criterion's checkbox at the head of its text, as a writer's form and a page drawn before the
#: parser took it off hand it back.
_WRITTEN_BOX = re.compile(r"^\[[ xX]\]\s+(?=\S)")


def _bar_lines(section: str, criteria: list[str], *, box: str) -> str:
    """The lines of a criteria `section` written again for `criteria`: ONE THE CARD ALREADY HOLDS IS
    ITS OWN LINES — its tick, its wrapped tail, its steps — and a new one is a bullet with `box`.

    A CRITERION COMES BACK WITHOUT ITS BOX AND, FROM A FIELD THAT HOLDS ONE A LINE, WITHOUT ITS
    SHAPE: a scenario of four lines is four items there. So what is compared is the criterion's
    text, whole, or as the next items of the list. Compared by its first line, as written, a wrapped
    criterion lost its tick and every step of a scenario became a criterion. One written twice is
    two: each is used once, in the card's order. WHAT STANDS AMONG THEM AND IS NO CRITERION stays,
    before the criterion it came before, or at the end when that one is gone."""
    from beeverforge.adapters.tracker.parse import notes_among_criteria, written_criteria
    from beeverforge.contracts.ticket import AcceptanceCriterion

    held = list(enumerate(written_criteria(section)))
    notes = notes_among_criteria(section)
    said = [_WRITTEN_BOX.sub("", str(c), count=1) for c in criteria]
    out: list[str] = []

    def the_notes_before(at: int) -> None:
        for k in range(at + 1):
            if notes[k]:
                out.append(("\n" if out else "") + notes[k] + "\n")
                notes[k] = ""

    the_notes_before(0)             # what opens the section opens it still
    n = 0
    while n < len(said):
        for at, mine in held:
            took = next((k for k in (1, len(mine.text.splitlines())) if _as_said(mine.text)
                         == _as_said(" ".join(said[n:n + k]))), 0)
            if took:
                held.remove((at, mine))
                the_notes_before(at)
                out.append(mine.lines)
                n += took
                break
        else:
            text = f"{box} {said[n]}" if box else said[n]
            out.append(AcceptanceCriterion(text=text).bullet())
            n += 1
    the_notes_before(len(notes) - 1)
    return "\n".join(out).replace("\n\n\n", "\n\n").rstrip("\n")


def _as_a_card_ref(ref: object) -> str:
    """A card as the fence writes it: `#12` for a bare number, `owner/repo#12` and `PROJ-12` as
    they are."""
    return ref_label(ref)


def _as_the_board_spells(tickets) -> dict[str, str]:
    """Each card of `tickets` by its key in capitals, as the board spells it."""
    return {str(t.number).upper(): t.number for t in tickets}


def _waits_as_written(card) -> list[str]:
    """What `card` said it waits for, whole: its cards, and the words that name none."""
    return [*card.depends_on, *card.waits_unread]


class WaitRefused(str):
    """Why a card cannot wait for another: the rule's clause in English — what the log and the
    operators' commands read, as before — that also carries its reason (`kind`: "itself",
    "absent", "circle"), the card (`ref`) and the circle shown (`path`), so a person's refusal says
    it in their language (`voice.wait_cannot_be`)."""

    kind: str
    ref: str
    path: str

    def __new__(cls, kind: str, ref: str, path: str = "") -> WaitRefused:
        from beeverforge.product.voice import _WAIT_CANNOT_BE

        made = super().__new__(cls, _WAIT_CANNOT_BE["en"][kind].format(ref=ref, path=path))
        made.kind, made.ref, made.path = kind, ref, path
        return made


def _a_wait_that_cannot_be(number: str, waits: list[str], tickets, *, default_repo: str = "",
                           graph: dict[str, list[str]] | None = None, named: str = "",
                           stood: list[str] | tuple = ()) -> str:
    """Why `number` cannot wait for `waits` — `""` when it can: a card waits for itself, for a
    card the board does not hold, or in a circle with others (lot 3 S2), which is shown whole,
    through cards of any requirement. A ref qualified with ANOTHER repository is that repository's
    card, never the default's of the same number. `graph` is the board's (`circles.of_the_board`),
    for a caller that asks about many cards; `named` is how the circle shows `number` when it is
    not its number (a card not opened yet, by its title).

    `stood` are the waits the card already carries: one on a card this board does not show is not
    refused again, or a person could not take another out. Itself and a circle always are."""
    from beeverforge.runtime import circles

    me = circles.key(number, default_repo)
    held = {circles.key(t.number, default_repo): ref_label(t.number) for t in tickets}
    if named:
        held[me] = named
    known = {*held, *(circles.key(w, default_repo) for w in stood)}
    for ref in waits:
        if circles.key(ref, default_repo) == me:
            return WaitRefused("itself", ref)
        if circles.key(ref, default_repo) not in known:
            return WaitRefused("absent", ref)
    if graph is None:
        # THE ONE PLACE A SPLIT IS FOLLOWED (`circles.with_the_splits`): the door where a person
        # changes what one card waits for. A caller that hands the graph it read (waits written in
        # a card's text, a title settled by the platform) is judged on that graph, as it was
        graph = circles.with_the_splits(circles.of_the_board(tickets, default_repo=default_repo),
                                        tickets, default_repo=default_repo)
    for ref in waits:
        found = circles.through({**graph, me: [circles.key(ref, default_repo)]}, me)
        if found:
            return WaitRefused("circle", ref, circles.shown([held.get(k, k) for k in found]))
    return ""


class _SplitProblem(NamedTuple):
    """What a corrected split puts at risk: the voice's key for the refusal, and the criteria it
    names. Not a sentence: the sentence is the voice's (`correction_refused`)."""

    reason: str
    what: str


def _split_uncovers(requirement, tickets, card, new_criteria: list[str],
                    old_criteria: list[str]) -> _SplitProblem | None:
    """`(reason, what)` when carrying `new_criteria` on `card` instead of `old_criteria` loses a
    criterion of the requirement, or may; None when the requirement stays covered (lot 3 S2).

    The requirement's criteria are compared with the union of what the cards that execute it carry
    (`norm_criterion`), the card's own list being `old` before and `new` after. A criterion carried
    before and by nobody after is `uncovered`. A criterion dropped that is none of the
    requirement's, while one of the requirement's is carried by no card (before or after), may be
    that one in other words: `ambiguous`. A closed card that was not delivered carries nothing."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.lifecycle.ports import withdrawn

    asked = {norm_criterion(c): c for c in must_be_true(getattr(requirement, "body", ""))}
    if not asked:
        return None

    def carried_by_the_others() -> set[str]:
        out: set[str] = set()
        for other in tickets:
            if other.number == card.number or requirement_a_card_executes(other.body or "") != (
                    requirement.number) or (other.state != "open" and withdrawn(other)):
                continue
            out |= {norm_criterion(c.text) for c in parse_ticket_body(
                id="", title="", body=other.body or "", repo="").acceptance_criteria}
        return out

    others = carried_by_the_others()
    before = others | {norm_criterion(c) for c in old_criteria}
    after = others | {norm_criterion(c) for c in new_criteria}
    lost = [asked[k] for k in asked if k in before and k not in after]
    if lost:
        return _SplitProblem("uncovered", "; ".join(f"“{c}”" for c in lost))
    dropped = [c for c in old_criteria if norm_criterion(c) not in {
        norm_criterion(n) for n in new_criteria}]
    stranger = [c for c in dropped if norm_criterion(c) not in asked]
    if stranger and any(k not in after for k in asked):
        return _SplitProblem("ambiguous", "; ".join(f"“{c}”" for c in stranger))
    return None


def _with_the_listed_bar(body: str, criteria: list[str]) -> str:
    """`body` with its acceptance criteria rewritten as the checkbox list `issue_body` writes,
    under the heading the card was written with — every other line as it was. The section ends at
    its last criterion: `_with_section` puts the one blank line after it, and a newline here was a
    second one the card had not been written with. A CRITERION THAT STAYS KEEPS ITS TICK
    (`_bar_lines`): correcting how a card is split unticked every one of them. One of an earlier
    text is let go, as in `_with_the_bar`."""
    from beeverforge.product.new_text import lifted

    old = _section_of(body, "Acceptance criteria")
    heading = old.split("\n", 1)[0].lstrip("#").strip() if old else "Acceptance criteria"
    listed = _bar_lines(old, criteria, box="[ ]")
    return _with_section(lifted(body), "Acceptance criteria", f"## {heading}\n\n{listed}")


#: The heading of the section that says how each criterion of a card is verified (lot 3 S2). A
#: heading the ticket parser names no field for, so the agent's brief carries it as written.
_VERIFIED_BY = "Verified by"


def _verified_by_of(body: str) -> dict[str, str]:
    """`{criterion: how}` from a card's `## Verified by` section — `{}` when it has none."""
    out: dict[str, str] = {}
    for line in _section_of(body, _VERIFIED_BY).splitlines()[1:]:
        said = line.strip().lstrip("-*").strip()
        if " — " in said:
            what, how = said.split(" — ", 1)
            out[" ".join(what.split())] = " ".join(how.split())
    return out


def _with_the_verification(body: str, verified: dict[str, str]) -> str:
    listed = "\n".join(f"- {c} — {how}" for c, how in verified.items())
    return _with_section(body, _VERIFIED_BY, f"## {_VERIFIED_BY}\n\n{listed}\n")


def _resume_not_sent(number: str, why: str, *, language: str | None) -> WriteResult:
    """A resume the engine did not take AFTER the card was written (#482) — said whole: why, and
    that what the person wrote stays on the card. An engine that could not be asked is a failure;
    a job no longer parked, or parked on a question, is a refusal."""
    from beeverforge.product import parked
    from beeverforge.product.voice import parked_said

    if why == parked.UNREACHABLE:
        return WriteResult(ok=False, refusal=NOT_REFUSED, ref=f"#{number}", detail=parked_said(
            "unreachable_written", ref=number, language=language))
    return WriteResult(ok=False, refusal=NOT_WAITING, ref=f"#{number}", detail=parked_said(
        "decision_written" if why == parked.DECISION else "not_parked_written", ref=number,
        language=language))


#: The section a parked card's instruction for the next attempt is written under (#482). A heading
#: the ticket parser names no field for, so the agent's brief carries it as written
#: (`parse.unnamed_text`, `agent.base._also_written`): `resume` carries no text, and the resumed
#: run reads the card again.
_NEXT_ATTEMPT = "Instruction for the next attempt"


def _with_the_instruction(body: str, text: str) -> str:
    """`body` with its instruction for the next attempt replaced by `text`, added when it has none
    (#482). One instruction at a time: the next attempt is told what to do now, not every past
    answer. Headings inside `text` are flattened, so it can never open a section of its own."""
    said = "\n".join(re.sub(r"^\s*#+\s*", "", line) for line in (text or "").strip().splitlines())
    return _with_section(body, _NEXT_ATTEMPT, f"## {_NEXT_ATTEMPT}\n\n{said}")


#: The requirement a card's title starts with: `REQ-0004: Reassign a request`.
_TITLE_PREFIX_RE = re.compile(r"^\s*(REQ-\d+)(?=\s*[:—–-])")
#: WHAT MAKES A QUESTION ONE ABOUT THE TITLE (#996), in each language a question may come in: the
#: old number alone is not enough, since the card's body cites it too.
_TITLE_WORDS = re.compile(r"(?i)\b(?:titles?|titled|t[ií]tulos?)\b")


def _rewritten(body: str, canonical: str, headings: tuple[str, ...]) -> str:
    """`body` with each of `headings` taken from `canonical` — INCLUDING the ones `canonical` does
    not have, which are REMOVED.

    THE ABSENT SECTION IS THE DANGEROUS ONE. These are the parts of a card this platform writes,
    re-derived here from a different requirement; one the new render is silent about is not one to
    keep, it is the retired text's — and it stays under a Source line telling whoever works the
    card not to go beyond the new requirement. A card carrying one fresh set and one stale one is
    the exact state the alignment exists to repair.

    `_with_section` leaves an empty section alone on purpose — `repoint_orphans` moves a citation
    and must not delete criteria it deliberately did not revise — so the removal is stated here,
    where the caller is replacing the whole set at once."""
    for heading in headings:
        section = _section_of(canonical, heading)
        body = _with_section(body, heading, section) if section \
            else _without_section(body, heading)
    return body


#: The heading `authoring.defect_body` writes over the promise a defect breaks. A HEADING, matched
#: as a whole line: a defect filed before its `## Source` existed cites its requirement here and
#: nowhere else, and it is as much a card of that requirement as one filed from it (#265 §6.1).
_DEFECT_CITES_RE = re.compile(r"^## (?:A promessa violada|The broken promise) — REQ-(\d{4})\s*$",
                              re.MULTILINE)


#: A requirement as a card names it in its own words: `REQ-0066`, `REQ-66`, `req 66` (#563 slice
#: 18c). The `REQ` prefix is required: "the 66 tests" is prose.
_REQUIREMENT_NAMED_RE = re.compile(r"\bREQ[- ]?#?(\d{1,6})\b", re.IGNORECASE)


def _requirements_named(text: str) -> list[int]:
    """Every requirement `text` names, in the order named, each once."""
    return list(dict.fromkeys(int(m.group(1)) for m in _REQUIREMENT_NAMED_RE.finditer(text or "")))


@dataclass(frozen=True)
class Carried:
    """What one card carries that another does not (#567): the acceptance criteria only it states,
    and the requirement it executes when the other executes another one or none."""

    criteria: tuple[str, ...] = ()
    executes: int | None = None
    #: Whether the closed card stated anything to compare — criteria, or the requirement it
    #: executes. A card of prose alone carries nothing the comparison can see, and that is not the
    #: same as carrying nothing (review of #602).
    stated: bool = True

    def __bool__(self) -> bool:
        return bool(self.criteria) or self.executes is not None


def _plain(text: str) -> str:
    """A criterion as compared: case, punctuation and spacing are not what it promises."""
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def only_in(closing: str, staying: str, *, at_most: int = 5) -> Carried:
    """What the card whose body is `closing` carries that the one whose body is `staying` does not
    — PURE, read with the parser the pickup gate reads with (#567).

    A criterion counts as carried when the other card does not state it, in any case or
    punctuation. Reworded criteria count as carried: the person reads them and decides, and an
    overlap that is only claimed is what this exists to stop."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    def criteria(body: str) -> list[str]:
        return [c.text.strip() for c in parse_ticket_body(id="", title="", body=body,
                                                         repo="").acceptance_criteria
                if c.text.strip()]

    stated = {_plain(c) for c in criteria(staying)}
    its_own = criteria(closing)
    only = tuple(dict.fromkeys(c[:160] for c in its_own if _plain(c) not in stated))[:at_most]
    executes = _cited_requirement(closing)
    return Carried(criteria=only,
                   executes=executes if executes != _cited_requirement(staying) else None,
                   stated=bool(its_own) or executes is not None)


def _executing(tickets, number: int, path: str = "") -> list:
    """The cards whose `## Source` says they execute requirement `number` — open and closed, in the
    board's order (#563 slice 18d). With the requirement's `path`, not a card filed from another
    file under the same number (#490, `_cards_filed_from_the_file`)."""
    tickets = _cards_filed_from_the_file(tickets, path)
    return [t for t in tickets or [] if _cited_requirement(getattr(t, "body", "") or "") == number]


def _takes(fn, name: str) -> bool:
    """Whether `fn` accepts the keyword `name` — a double or an older role's `issues_for` does not
    take what this breakdown hands a newer one, and is called as before."""
    import inspect

    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind is inspect.Parameter.VAR_KEYWORD
                                 for p in params.values())


class _Fence:
    """What a breakdown asks the board before each card it files (#563 slice 18d, ADR-0051 D18
    item 4): which cards execute its requirement now, against those that did when it began and
    those it has filed itself. One that appeared in between — filed by hand, or by another
    surface — stops the fronts not yet filed, and each is said as held, naming that card.

    ITS OWN CARDS ARE NEVER STRANGERS: every card a breakdown files executes its requirement, and
    a re-read that counted them would hold the second front on the first. A board that could not
    be read when the breakdown began, or now, cannot tell new from old, and files as before: a
    duplicate beats work silently dropped (`_reused_card`'s rule)."""

    def __init__(self, module, number: int, carrying, path: str = "") -> None:
        #: the requirement's file (#490): a card filed from another file under its number is no
        #: card of it, before the breakdown began (`carrying`) or since
        self.module, self.number, self.path = module, number, path
        self.known = (None if carrying is None
                      else {canonical_ref(t.number) for t in carrying})
        self.own: set[str] = set()
        self.rewritten: set[str] = set()
        self.stopped = None

    def before(self, draft) -> WriteResult | None:
        """Under the semaphore, just before the write: the held result, or None to file."""
        if self.known is None:
            return None
        tickets, error = self.module._read_board(fresh=True, whole=True)
        if error:
            log.warning("BEEVERFORGE_PRODUCT_BREAKDOWN_UNFENCED req=%s — the board could not be "
                        "read before a card; filing it as before", self.number)
            return None
        arrived = [t for t in _executing(tickets, self.number, path=self.path)
                   if canonical_ref(t.number) not in self.known | self.own]
        if not arrived:
            return None
        self.stopped = arrived[0]
        log.info("BEEVERFORGE_PRODUCT_BREAKDOWN_FENCED req=%s card=%s — a card of the requirement "
                 "appeared while it was broken down; the fronts not yet filed are held",
                 self.number, canonical_ref(self.stopped.number))
        return self.held(draft)

    def held(self, draft) -> WriteResult:
        from beeverforge.product.voice import breakdown_said

        lang = getattr(getattr(self.module, "project", None), "language", None)
        ref = getattr(self.stopped, "number", "")
        return _because(_held(breakdown_said("carried_meanwhile", title=draft.title.strip(),
                                             ref=ref, language=lang),
                              act="break a requirement into work",
                              why=f"a card of REQ-{self.number} appeared while it was broken down"),
                        breakdown_said("because_meanwhile", ref=ref, language=lang))

    def filed(self, result: WriteResult) -> None:
        """A card this breakdown filed — never a stranger to its own next re-read."""
        if result.ok and result.ref:
            self.own.add(canonical_ref(result.ref))
            if result.rewritten:
                self.rewritten.add(canonical_ref(result.ref))


def _breakdowns_of(project):
    """Which requirements' breakdowns run now, for the role to read (#563 slice 18e, ADR-0051 D18
    item 5) — one listing of the engine; `running=None` when it cannot be asked, which the role
    reads as unknown, never as "not running"."""
    import logging

    from beeverforge.product import breaking, unfiled
    from beeverforge.product.role import Breakdowns

    try:
        missing = {n: [f["front"] for f in fronts if f["front"]]
                   for n, fronts in unfiled.left_out(project).items()}
    except Exception:  # noqa: BLE001 — the parts cards wait on are read off the board all the same
        logging.getLogger("beeverforge.product").info(
            "the parts of %s's requirements with no card could not be listed; the role reads only "
            "the ones its cards wait on", getattr(project, "name", "?"), exc_info=True)
        missing = {}
    try:
        outcomes = unfiled.outcomes(project)
    except Exception:  # noqa: BLE001 — the role reads the parts without what became of them
        logging.getLogger("beeverforge.product").info(
            "what became of the missing parts of %s could not be read",
            getattr(project, "name", "?"), exc_info=True)
        outcomes = {}
    try:
        return Breakdowns(running=frozenset(breaking.running_numbers_now(project)),
                          missing=missing, outcomes=outcomes)
    except Exception:  # noqa: BLE001 — unknown is an answer the index says
        logging.getLogger("beeverforge.product").info(
            "the running breakdowns of %s could not be listed; the role reads them as unknown",
            getattr(project, "name", "?"), exc_info=True)
        return Breakdowns(running=None, missing=missing, outcomes=outcomes)


def _cited_requirement(body: str) -> int | None:
    """The requirement a card says it EXECUTES, read from its own `## Source` section — or, for a
    defect, from the heading naming the promise it breaks.

    Only from there. A number in the objective is prose — somebody explaining themselves — while
    the Source line is the one an executor is told not to go beyond, and repointing on a mention
    would rewrite cards nobody claimed were derived from anything. The defect's heading is the
    same kind of line: the platform wrote it, over the one requirement the fix must restore."""
    m = _CITES_RE.search(_section_of(body or "", "Source"))
    if m:
        return int(m.group(1))
    m = _DEFECT_CITES_RE.search(body or "")
    return int(m.group(1)) if m else None


#: The citation a card's `## Source` writes after the requirement's number: its path in backticks
#: and, when one was read, `@` and the commit in backticks (`authoring.issue_body`).
_FILED_AT_RE = re.compile(r"`(?P<path>[^`\s]+\.md)`(?:\s*@\s*`(?P<commit>[0-9a-f]+)`)?")


@dataclass(frozen=True)
class Cited:
    """What a card says it executes, as its `## Source` records it (#490): the requirement's number,
    and where it was filed from — `path` and `commit` are `""` when the card does not record them
    (a defect's heading, a card written by hand)."""

    number: int
    path: str = ""
    commit: str = ""


def _cited_identity(body: str) -> Cited | None:
    """The requirement a card executes, WITH the identity it was filed from (#490) — None when it
    cites none. `_cited_requirement` is its number; a number alone is reused when its requirement
    is removed, the path and commit are not."""
    number = _cited_requirement(body)
    if number is None:
        return None
    source = _section_of(body or "", "Source")
    at = source.find(f"REQ-{number:04d}")
    m = _FILED_AT_RE.search(source, at) if at >= 0 else None
    return Cited(number=number, path=m.group("path") if m else "",
                 commit=(m.group("commit") or "") if m else "")


def _cards_filed_from_the_file(tickets, path: str) -> list:
    """`tickets` less any card whose `## Source` records a requirement file other than `path` —
    all of them when `path` is "" or a card records none (#490). Compared by file name: the corpus
    reads bare names, a card cites the directory too."""
    from beeverforge.product.corpus import file_name

    if not file_name(path):
        return list(tickets or [])
    out = []
    for t in tickets or []:
        cited = _cited_identity(getattr(t, "body", "") or "")
        if cited is None or not cited.path or file_name(cited.path) == file_name(path):
            out.append(t)
    return out


def _delivered_as(loop, corpus) -> str:
    """What the acceptance judge is told was delivered — what the person was told."""
    from beeverforge.product import followup

    marks = loop.context or {}
    if marks.get("ticket"):
        # A CARD SOMEBODY ASKED FOR IS NOT A REQUIREMENT (#481): the judge is told about the card,
        # as the person was — the loop's subject is only a handle
        title = str(marks.get("title") or "")
        return "the card they asked for" + (f": {title}" if title else "")
    if followup.gone_from(loop, corpus):
        # THE REQUIREMENT IT WAS FILED FROM IS GONE (#490): another text may carry its number now,
        # and "requirement N" would ask about that one
        cards = ", ".join(ref_label(r.strip()) for r in str(marks.get("issues") or "").split(",")
                          if r.strip())
        return (f"the cards {cards} of the requirement filed as "
                f"{followup.filed_from(loop)[0]}, since removed")
    # WHAT IT IS, NOT ITS NUMBER ALONE: "requirement 11" told the judge nothing by which to say that
    # a message is about something else
    cards = ", ".join(ref_label(r.strip()) for r in str(marks.get("issues") or "").split(",")
                      if r.strip())
    req = followup.requirement_of(loop, corpus)
    title = str(getattr(req, "title", "") or "")
    return (f"requirement {loop.subject}" + (f": {title}" if title else "")
            + (" (a reported defect)" if marks.get("defect") else "")
            + (f" ({cards})" if cards else ""))


def _with_their_cards(corpus, cards) -> list:
    """The corpus's findings, and on a requirement superseded by a dropped one the cards that cite
    it, the delivered ones said as delivered."""
    out = []
    for f in corpus.findings:
        if f.code == "superseded-by-dropped":
            citing = [ref_label(str(c.number)) + (" (delivered)" if getattr(c, "delivered", False)
                                                  else "")
                      for c in cards
                      if (req := corpus.by_number(_cited_requirement(
                          getattr(c, "body", "") or "") or 0)) is not None and req.path == f.path]
            if citing:
                f = f.model_copy(update={"message": f"{f.message} Cited by {', '.join(citing)}."})
        out.append(f)
    return out


def _errors_in(findings) -> list:
    """The findings that say a requirement cannot be trusted."""
    return [f for f in findings if f.level == "error"]


def _successor(corpus, number: int) -> int | None:
    """The PROMISE at the end of a supersession chain, or None.

    FOLLOWED TO THE END, NOT ONE HOP: 0002 → 0004 → 0006 has to land on 0006, and a card repointed
    at 0004 would be an orphan again the moment anybody looked at it.

    A PROMISE, NOT MERELY A TEXT THAT IS STILL LIVE. `proposed` and `observed` are live — neither
    is superseded nor dropped — and neither is something the factory may be pointed at.
    `propose_requirement` stamps `superseded-by` on the predecessors in the SAME commit that writes
    the replacement as `proposed`, and the recovery sweep merges it into the branch everyone reads
    before anybody has said yes. Landing on `is_live` therefore retargeted thirteen cards onto a
    text the client had not agreed to, unattended, within the hour — and announced it to them. This
    is `break_down`'s rule, which was stated one method away and not copied.

    None for an abandoned requirement, and None while the replacement is only proposed: nothing has
    taken its place YET, the cards stay where they are, and the next sweep after the confirmation
    repairs them. None for a chain that loops or dangles, for the same reason `corpus._cross_check`
    calls a dangling pointer worse than no pointer at all.

    "NOTHING TO AIM AT" IS NOT "NOTHING THERE", and a caller must not read it as one. Whether a
    replacement EXISTS is a different question with a different answer — REQ-0008 `superseded-by
    0009` with 0009 still `proposed` is the ordinary healthy shape — and answering it from this
    None told a client a readable text could not be found. Anything that has to NAME the
    replacement rather than act on it walks the chain for that question, never this one."""
    seen: set[int] = set()
    current = corpus.by_number(number)
    while current is not None and not current.is_promise:
        if current.superseded_by is None or current.number in seen:
            return None
        seen.add(current.number)
        current = corpus.by_number(current.superseded_by)
    return current.number if current is not None else None


def _not_a_promise(number: int, requirement, *, language: str | None = None) -> str:
    """Why the factory may not be aimed at this text, in the client's terms — ONE sentence for the
    two acts that aim it (`break_down` files work from a requirement, `align_card` rewrites a card
    against one), because a person told two different things about one rule learns the rule is
    arbitrary.

    Three answers, not one, and the difference is what the person can do next: a retired text has a
    replacement to ask about, a proposal needs a yes, and a reading of the code was never a promise
    at all — telling somebody "it is not agreed" about a brownfield observation invites them to
    agree to a description of the bugs the product already has. Which one is decided here, on the
    requirement; the words are the voice's, in the conversation's language (#513)."""
    from beeverforge.product.corpus import OBSERVED
    from beeverforge.product.voice import not_a_promise

    reason = ("retired" if not requirement.is_live
              else "observed" if requirement.status == OBSERVED else "proposed")
    return not_a_promise(reason, number=number, language=language)


#: What an EXISTING card is told when the breakdown reuses it for a new requirement (#160). It
#: lands on the client's own card, unprompted — the link would otherwise live in one chat message
#: and nowhere anybody will look.
_ALSO_SERVES = {
    "pt-BR": ("Este cartão também atende o requisito {number} — {title}. Nenhum cartão novo foi "
              "criado para essa frente."),
    "en": ("This card also serves requirement {number} — {title}. No new card was created for "
           "that strand."),
}

#: The one PROSE line `_with_criteria` writes under the headings (#160).
_CRITERIA_FROM_WHAT_WAS_THERE = {
    "pt-BR": "critérios escritos a partir do que já estava descrito.",
    "en": "criteria written from what was already described.",
}


def _with_criteria(body: str, answer: dict, *, agent: str = "",
                   language: str | None = None) -> str:
    """The original text plus what must be true. APPENDED, never replaced: somebody wrote that
    description, and an agent that silently rewrites it teaches people to distrust everything it
    touches.

    THE HEADINGS ARE THE PLATFORM'S, THE SENTENCE IS THE CLIENT'S (#160). This wrote three
    Portuguese headings — "Critérios de aceite", "Fora de escopo", "Em aberto" — into cards that
    `authoring.py` writes in English, on any project, in any language. That is not a translation
    bug, it is the SECOND NAME that `_ALSO_CALLED` exists to survive, minted by us: a card through
    both writers carries two contradictory acceptance sections and whoever picks it up builds the
    older promise.

    A heading here is read back — `_section_re` matches it, and the executor's "nothing beyond the
    requirement" rule stands on it — so it is an identity, not prose, and identities do not get
    translated (`techlead/voice.py` states the rule for the other phrasebook). The signature line
    under it IS prose, and that is what follows the project's language.
    """
    from beeverforge.product.voice import _pick, signature

    parts = [(body or "").rstrip(), "", "## Acceptance criteria", ""]
    parts += [f"- [ ] {c}" for c in answer.get("criteria") or []]
    if answer.get("out_of_scope"):
        parts += ["", "## Out of scope", ""] + [f"- {c}" for c in answer["out_of_scope"]]
    if answer.get("questions"):
        parts += ["", "## Open questions", ""] + [f"- {q}" for q in answer["questions"]]
    parts += ["", f"_{signature(agent, language=language)} "
                  f"{_pick(_CRITERIA_FROM_WHAT_WAS_THERE, language)}_"]
    return "\n".join(parts)


#: A card is a card: a request and a defect asked for the same thing are one piece of work, and
#: the second of them is linked to the first rather than filed beside it.
_CARD_KINDS = ("ticket", "defect")


def _owed(subject: str, marks: dict[str, str], *, conversation: str, requester: str) -> dict:
    """THE PROMISE A CARD'S DOOR OPENS (`Loops("open")`, #414) — a reported defect's and a card
    somebody asked for (#481), with its filing, and a requirement's, with each card of its
    breakdown (`promised`) — built one way so the three cannot drift: one delivery loop per
    subject. Who asked travels as the ledger keeps it, a digest (`delivered_to`), so the card's
    record never holds a name."""
    from beeverforge.product.followup import delivered_to

    return {"subject": subject, "context": {**marks, **delivered_to(conversation, requester)}}


def _filed_as(module, requirement) -> dict[str, str]:
    """The requirement's identity as its cards cite it in `## Source` (`_issue_body`): its path
    and the commit, twelve characters, they were filed at (#490) — nothing for a requirement that
    names no file, which is then followed by its number alone, as before."""
    if not getattr(requirement, "path", ""):
        return {}
    return {"path": module._requirement_path(requirement),
            "commit": str(module.context().docs_commit or "")[:12]}


def _promised_id(project: str, card: str, owed: dict) -> str:
    """The id of `promised` for `card` joining ONE promise — its subject and every card of it — so
    a retried breakdown is answered from the card's record and never recorded or applied twice
    (ADR-0055 D5, #414). A later breakdown of the same requirement over other cards is another
    promise to this card, recorded; while the first still waits, it opens nothing (`loops.owe`)."""
    import hashlib

    from beeverforge.contracts.refs import canonical_ref

    issues = str(((owed or {}).get("context") or {}).get("issues") or "")
    seed = f"{project}|{canonical_ref(card)}|{(owed or {}).get('subject', '')}|{issues}"
    return f"promised-{hashlib.sha256(seed.encode()).hexdigest()[:20]}"


def _imported_and_noted(project, **land):
    """The import's write, as the product's semaphore runs it (`ProductModule.import_requirements`):
    `importing.land_import`, and every requirement it landed noted as SAVED in the product's write
    sequence — so a conversation about to write the same title at this moment is told it was just
    written, by the check every proposal already makes (ADR-0051 D7)."""
    from beeverforge.product import importing, semaphore

    result = importing.land_import(**land)
    if result.ok and not result.existed and result.plan is not None:
        for row in result.plan.requirements:
            if row.kind not in (importing.NEW, importing.REVISION):
                continue
            try:
                semaphore.note(project, state=semaphore.SAVED, kind="requirement",
                               text=row.title, ref=f"REQ-{row.number:04d}")
            except Exception:  # noqa: BLE001 — written; only the sequence missed it
                log.warning("the import's REQ-%04d was not noted in the write sequence",
                            row.number, exc_info=True)
    return result


def _decisions_in_documents(project):
    """`path → [decision]`: what a document of the product raises, as the documents' pass read it
    (`documents/reading.py`, a model's reading, marked as one) — what an import's review asks
    about the documents it landed (#994). A document not read yet raises nothing yet."""
    from beeverforge.product.documents.store import Store
    from beeverforge.product.key import product_key

    store = Store(product_key(project))
    try:
        paths = store.index().get("paths") or {}
    except (OSError, ValueError) as exc:
        log.warning("[%s] the documents' index could not be read (%s) — an import's review asks "
                    "about no document's decisions this time", getattr(project, "name", "?"), exc)
        paths = {}

    def decisions(path: str) -> list[str]:
        entry = paths.get(path) or {}
        record = store.get(path, str(entry.get("digest") or "")) if entry else None
        return [d.text for d in (record.decisions if record is not None else [])]

    return decisions


def _today() -> str:
    """Today, as the day an import is planned on — its id's first half (`importing.import_id`)."""
    from datetime import UTC, datetime

    return datetime.now(UTC).date().isoformat()


def _one_event_for_the_import(project, record, *, conversation: str = "") -> bool:
    """The announcement an import's documents are read with: none. The import says what arrived
    as one event (#994), and a room is not told one document at a time what a single act brought
    in."""
    del project, record, conversation
    return False


def _saved_in_the_repository(result: WriteResult) -> tuple[str, str] | None:
    """What a write to the context repository saved, for the product's write sequence — or None
    when it saved nothing new (refused, or already there)."""
    return (result.ref, result.url) if result.ok and not result.existed else None


def _anew_first(replaced: set[str], same):
    """`same`, asked only when nothing of what was saved is a requirement the draft writes anew:
    that one is known by its number, and no model is asked."""
    return lambda text, items: next((i for i in items if i.ref in replaced), None) or same(
        text, items)


def _saved_meanwhile(item, *, anew: bool, language: str | None) -> WriteResult:
    """What a proposal is answered when a requirement was saved since its own check: linked to the
    one that is the same request, or told that the one it writes `anew` has another text by now."""
    from beeverforge.product.voice import just_asked_for_a_requirement, just_revised

    number = _req_number(item.ref)
    if anew:
        return WriteResult(ok=False, refusal=ALREADY_THERE, existed=True, just_asked=True,
                           ref=item.ref, number=number,
                           detail=just_revised(number=number, title=item.text, language=language))
    return WriteResult(ok=False, refusal=ALREADY_THERE, existed=True, just_asked=True,
                       ref=item.ref, number=number, detail=just_asked_for_a_requirement(
                           number=number, title=item.text, language=language))


def _saved_on_the_board(result: WriteResult) -> tuple[str, str] | None:
    """The card a filing opened — its ref and where a person follows it — or None."""
    return (result.ref, result.url) if result.ok and not result.existed else None


def _the_card_just_asked_for(item) -> WriteResult:
    """A card saved moments ago in another conversation, answered AS this filing: nothing new is
    opened, the person is linked to it, and nothing about who asked travels (ADR-0051 D9)."""
    return WriteResult(ok=True, existed=True, just_asked=True, ref=item.ref, url=item.url)


def _req_number(ref: str) -> int:
    """`REQ-0041` → 41; 0 when the ref carries no number."""
    digits = re.sub(r"[^0-9]", "", str(ref or ""))
    return int(digits) if digits else 0


def _in_repository_terms(module, value, home: str = "", *, product_wide: bool = False):
    """What the role wrote, with each path as the repository the card lands in reads it
    (`workspace.as_the_repository_reads`): a string, a list or a mapping of them, or a draft's own
    words, every field of it.

    `product_wide`: words that belong to the whole product rather than to one card's repository —
    a reply, a requirement (#672). A product of one repository reads its own paths from its root;
    in a product of several, every path names its repository, because no one of them is home.

    A MODULE MISSING WHAT THIS READS (a test's stand-in) GETS THE WORDS AS WRITTEN, like any other
    rewrite that cannot be made.

    THE VIEW'S OWN PLACEMENTS when this module composed one this turn. Otherwise each declared
    source is placed as `compose` would place it: a yes is often a later turn than the
    proposal, and composing a view to file a card would bring every source up for one
    rewrite. A card that cannot be rewritten is filed as the role wrote it, and logged."""
    from beeverforge.product.workspace import _placements, as_the_repository_reads

    try:
        mounted = getattr(module, "_mounted_sources", None) or {}
        placed = {repo: Path(path).name for repo, path in mounted.items()}
        if not placed:
            from beeverforge.product.sources import declared

            placed = _placements(declared(module.context().docs_path).repos
                                 or [module._source_repo()])
        home = ((next(iter(placed)) if len(placed) == 1 else "") if product_wide
                else home or module._source_repo())
        view = getattr(module, "_combined", None) if mounted else None
    except Exception:  # noqa: BLE001 — a card filed as the role wrote it beats one not filed
        log.warning("BEEVERFORGE_PRODUCT_PATHS_NOT_REWRITTEN project=%s — the role's paths "
                    "are left as its view reads them",
                    getattr(getattr(module, "project", None), "name", "?"), exc_info=True)
        return value

    def _one(text):
        if not isinstance(text, str):
            return text
        rewritten = as_the_repository_reads(text, home=home, placed=placed, view=view)
        if view is None and rewritten != text:
            # WITHOUT A VIEW, ONE CASE CANNOT BE TOLD APART: a repository laid out as `src/<name>/`
            # itself reads `src/<name>/x` as its own file, and here it was read as the view's. Said
            # here so the ambiguous rewrite stays visible (review of #654).
            log.info("BEEVERFORGE_PRODUCT_PATHS_REWRITTEN_WITHOUT_VIEW project=%s — read as the "
                     "role's view; a repository laid out as src/<name>/ itself cannot be told "
                     "apart here", getattr(getattr(module, "project", None), "name", "?"))
        return rewritten

    import dataclasses
    from types import SimpleNamespace

    def _walk(value):
        if isinstance(value, str):
            return _one(value)
        if isinstance(value, list | tuple):
            return type(value)(_walk(v) for v in value)
        if isinstance(value, dict):
            return {k: _walk(v) for k, v in value.items()}
        # EVERY FIELD OF A DRAFT, its nested ones too: a requirement's `why` and its conflicts'
        # explanations cited the view's paths as well as its criteria (#672)
        if hasattr(value, "model_copy") and hasattr(type(value), "model_fields"):
            return value.model_copy(update={f: _walk(getattr(value, f))
                                            for f in type(value).model_fields})
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return dataclasses.replace(value, **{f.name: _walk(getattr(value, f.name))
                                                 for f in dataclasses.fields(value) if f.init})
        if isinstance(value, SimpleNamespace):
            return SimpleNamespace(**{k: _walk(v) for k, v in vars(value).items()})
        return value

    return _walk(value)
