"""The open cards that cite a design record by the path it had before it moved, corrected on the
board (T7, MOVE).

SEEN ON A DEPLOYMENT: a project's records moved to its context repository, and five open cards
went on naming them under the code repository's folder. The start check of one said its criterion
needed a file "in neither the code repository nor the product's documents", while the record sat in
the product's documents under another folder.

EVERY READER FOLLOWS A FORMER PATH NOW (`product/records.py::moved_to`), so no card is held for
one. The card is corrected all the same, because people read it: `beeverforge records move` lists
the open cards that cite the records it moves, and corrects them when it has moved them;
`beeverforge records cards` does it for a project whose records moved before. Listed first, written
only with `--apply`.

WHAT IS WRITTEN is the path, in the card's text and in its front matter, through the card's own
door with one comment that says each path and what it became; nothing else of the card changes. A
card that only CITES a record still delivers what it delivered: a path under the product's records
folder reads as a document the card delivers, so what it delivers is written on it when the new path
would change the answer. Left as they are, and said: a card being worked on, whose agent works from
the text it was given. The card that takes the records out of the code repository names where they
WERE on purpose, and is not one of them.

THE FORMER PATH IS READ, NEVER GUESSED: from the move's own plan, or from what each record says of
itself (`moved_from:` in its front matter).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from beeverforge.contracts.refs import ref_label, ref_sort_key
from beeverforge.product import card_text

log = logging.getLogger("beeverforge.onboarding.records_cited")

_SAID = {
    "en": "This card named design records where they no longer are. They live in the product's "
          "documents now (`{repo}`), and the card names them there:",
    "pt-BR": "Este cartão citava registros de design onde eles já não estão. Eles vivem agora nos "
             "documentos do produto (`{repo}`), e o cartão passa a citá-los lá:",
}


@dataclass(frozen=True)
class CitingCard:
    """One open card that cites moved records: each `(former path, where it is now)`, and what came
    of correcting it — `written`, or `why` it was not."""

    ref: str
    title: str
    paths: tuple[tuple[str, str], ...]
    written: bool = False
    why: str = ""


def _former(path: str) -> str:
    """`path` as a card may cite it, with the repository's scheme before it: `code:docs/adr/…`."""
    return (rf"(?<![\w/.\-])(?P<scheme>(?:code|context)\s*:\s*)?(?:\./)?{re.escape(path)}"
            rf"(?![\w\-/]|\.\w)")


def rewritten(body: str, moved: Mapping[str, str]) -> tuple[str, tuple[tuple[str, str], ...]]:
    """`(body naming each record of `moved` where it is now, the paths that changed)`. A path inside
    a longer one, or inside a link, is another path and is left."""
    text, found = body or "", []
    for was, now in moved.items():
        def put(match: re.Match, now: str = now) -> str:
            return f"context:{now}" if match.group("scheme") else now

        text, n = re.subn(_former(was), put, text)
        if n:
            found.append((was, now))
    return text, tuple(found)


def _corrected(card, body: str, moved: Mapping[str, str], records_dir: str
               ) -> tuple[str, tuple[tuple[str, str], ...]]:
    """`rewritten`, with what the card delivers kept as it was (see the module's words)."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.product.authoring import with_delivers
    from beeverforge.product.delivery import BOTH, DOCUMENTS, delivery_of

    after, found = rewritten(body, moved)
    if not found:
        return body, ()
    again = parse_ticket_body(id=card.id, title=card.title, body=after, repo="")
    was = delivery_of(card, context=True, records_dir=records_dir)
    wanted = str(getattr(card, "deliverable_path", "") or "").strip().removeprefix("./")
    if wanted in moved:
        # IT WRITES THE RECORD ITSELF, and said so by its path in the code repository: the record is
        # delivered where it lives, with whatever else the card delivers
        kind = BOTH if was.kind == BOTH or (
            delivery_of(again, context=True, records_dir=records_dir).kind == BOTH) else DOCUMENTS
        return with_delivers(after, kind, no_path=True), found
    if delivery_of(again, context=True, records_dir=records_dir).kind != was.kind:
        after = with_delivers(after, was.kind)
    return after, found


def citing(tickets, moved: Mapping[str, str]) -> list[CitingCard]:
    """The open cards of `tickets` (`triage.Ticket`) that cite a record of `moved` by its former
    path, in board order. Pure."""
    from beeverforge.onboarding.records_card import titles

    out = []
    for t in sorted(tickets or (), key=lambda t: ref_sort_key(t.number)):
        if t.state == "closed" or (t.title or "").strip() in titles():
            continue
        _text, found = rewritten(t.body or "", moved)
        if found:
            out.append(CitingCard(ref_label(t.number), (t.title or "").strip(), found))
    return out


def note(paths, *, repo: str, language: str | None) -> str:
    """The comment on a corrected card: each path it named, and where the record is."""
    from beeverforge.techlead.voice import pick

    return "\n".join([pick(_SAID, language).format(repo=repo), "",
                      *(f"- `{was}` → `{now}`" for was, now in paths)])


def correct(project, cards: list[CitingCard], moved: Mapping[str, str], *, repo: str,
            records_dir: str, tracker, board=None) -> list[CitingCard]:
    """Each of `cards` read again and corrected through its door, with one comment; what could not
    be written keeps the card as it was and says why. NEVER RAISES: the records are moved."""
    out = []
    for card in cards:
        try:
            why = _correct_one(project, card, moved, repo=repo, records_dir=records_dir,
                               tracker=tracker, board=board)
        except Exception as exc:  # noqa: BLE001 — one card never stops the others
            why = " ".join(str(exc).split())[:200] or type(exc).__name__
        if why:
            log.warning("BEEVERFORGE_RECORDS_CITED_UNCORRECTED project=%s card=%s — %s",
                        getattr(project, "name", "?"), card.ref, why)
        out.append(replace(card, written=not why, why=why))
    return out


def _correct_one(project, card: CitingCard, moved, *, repo: str, records_dir: str, tracker,
                 board) -> str:
    from beeverforge.contracts.ticket import TECH_LEAD
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.product.language import recorded

    ticket = tracker.get_ticket(card.ref)
    body, found = _corrected(ticket, str(getattr(ticket, "raw", "") or ""), moved, records_dir)
    if not found:
        return ""                       # corrected meanwhile: there is nothing left to write
    failed: list[str] = []

    def act():
        try:
            card_text.write(tracker, card.ref, str(getattr(ticket, "raw", "") or ""), body)
        except Exception as exc:  # noqa: BLE001 — said by the caller; nothing was written
            failed.append(" ".join(str(exc).split())[:200] or type(exc).__name__)
            return "unwritten"
        return None

    facts = {"note": note(found, repo=repo, language=recorded(project))}
    moved_it = transition(project, card.ref, CardEvent.EDITED, by=TECH_LEAD, facts=facts, act=act,
                          tracker=tracker, board=board)
    return failed[0] if failed else str(moved_it.refused or "")


def moved_from(context: Path, folder: str) -> dict[str, str]:
    """`{former path: path now}` for every record of `folder` in the context repository at `context`
    that says where it came from (`move_records.MOVED_FROM`: `<repository>:<path>@<commit>`)."""
    from beeverforge.onboarding.move_records import MOVED_FROM
    from beeverforge.product.records import listing

    out: dict[str, str] = {}
    for record in listing(context, folder)[0]:
        said = re.search(rf'^{MOVED_FROM}:\s*"?[^:"\n]+:(?P<path>[^"@\n]+)@', record.text,
                         re.MULTILINE)
        if said and said.group("path").strip() != record.path:
            out[said.group("path").strip()] = record.path
    return out


def lines(cards: list[CitingCard], *, applied: bool) -> list[str]:
    """The cards as an operator reads them: what each cites, and what came of it."""
    if not cards:
        return ["No open card cites a moved record by its former path."]
    done = sum(c.written for c in cards)
    out = [f"{done} of {len(cards)} open card(s) corrected:" if applied else
           f"{len(cards)} open card(s) cite them by their former path — `--apply` corrects each, "
           f"with one comment on it:"]
    for c in cards:
        mark = "→" if not applied else "✓" if c.written else "✗"
        out.append(f"  {mark} {c.ref} {c.title}" + (f" — not corrected: {c.why}" if c.why else ""))
        out += [f"      {was} → {now}" for was, now in c.paths]
    return out


class Unread(RuntimeError):
    """The board or the context repository could not be read: never "no card cites them"."""


def open_cards(project, moved: Mapping[str, str]) -> list[CitingCard]:
    """`citing` over `project`'s whole board. Raises `Unread` when it cannot be read."""
    from beeverforge.product.board import read_board

    tickets, error = read_board(project, limit=0, fresh=True)
    if error:
        raise Unread(f"the board could not be read: {error}")
    return citing(tickets, moved)


def after_an_earlier_move(project, *, apply_it: bool = False) -> list[CitingCard]:
    """`beeverforge records cards`: the open cards of a project whose records moved before, listed —
    and corrected with `apply_it`. Raises `Unread` when what it needs could not be read."""
    import shutil

    from beeverforge.onboarding.move_records import _tracker_and_board
    from beeverforge.onboarding.propose_manifest import clone_for_proposal, scrub
    from beeverforge.product.onboard import context_clone_url
    from beeverforge.runtime.product_material import docs_repo_of, records_dir_in

    docs = docs_repo_of(project)
    if not docs:
        raise Unread("the project names no context repository, so its design records never moved")
    context, why = clone_for_proposal(clone_url=context_clone_url(project, docs),
                                      base=getattr(project.product, "declared_docs_branch", ""))
    if context is None:
        raise Unread(f"could not clone {docs} ({' '.join(scrub(why).split())[-200:]})")
    try:
        folder = records_dir_in(Path(context), project=project.name)
        moved = moved_from(Path(context), folder) if folder else {}
    finally:
        shutil.rmtree(context, ignore_errors=True)
    if not moved:
        return []
    found = open_cards(project, moved)
    if not apply_it or not found:
        return found
    tracker, board, why = _tracker_and_board(project)
    if tracker is None:
        raise Unread(f"the tracker could not be reached ({why})")
    return correct(project, found, moved, repo=docs, records_dir=folder, tracker=tracker,
                   board=board)
