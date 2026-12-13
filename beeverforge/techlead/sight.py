"""What the Tech Lead SEES of the whole factory, as facts it can open (S5(b), #1026).

Until now it saw one stopped card at a time, with that card's comments and verdicts. It did not see
the queue behind a stop, what each queued card waits for, which queued card would stop at its start,
or what the product had recorded (requirements, decisions, documents) -- so it answered "I do not
know" about things the record said. This module reads those and renders them as files for the pack
(`techlead/pack.py`), and gives the rounds (`techlead/watch.py`) the one verdict they need.

THE READINESS VERDICT ARRIVES THROUGH A SEAM, `queue_not_ready`. The check itself is
`beeverforge.product.readiness` (slice S1, written elsewhere). Where that module is absent the seam
answers `[]` -- "nothing is known to stop" -- and the queue file says the verdict was not asked, so
absence is never read as every card being ready.

NOTHING HERE RAISES. A fact that could not be read is a named gap in the pack's manifest, never an
empty section: an unreadable board is not an empty queue.
"""

from __future__ import annotations

import importlib
import logging
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("beeverforge.techlead")

#: Cards of the queue read for their readiness and their waits. A queue longer than this is cut and
#: the file says so; the rounds see the first of it, which is what starts next.
QUEUE_CAP = 40

#: What of the product's record is mounted, by folder: the requirements (where its decisions are
#: written), its domain (facts and vocabulary) and its documents. NAMED, never "everything": the
#: docs repository may hold files nobody meant a chat to read.
_RECORD_DIRS = ("domain", "decisions", "documents")


@dataclass(frozen=True)
class NotReady:
    """A queued card the start check says cannot start."""

    ref: str
    title: str
    reason: str
    #: the kinds of problem that block it (`readiness.Problem.kind`), so a caller can tell what only
    #: a person can settle from what the card's writer can fix
    kinds: tuple[str, ...] = ()
    #: what each problem is about, as written (criteria, references, passages), in problem order
    about: tuple[tuple[str, ...], ...] = ()


# -- the seam ------------------------------------------------------------------------------------

def _readiness_module():
    """`beeverforge.product.readiness`, or None while that slice is not in this tree."""
    try:
        return importlib.import_module("beeverforge.product.readiness")
    except ModuleNotFoundError as exc:
        if exc.name != "beeverforge.product.readiness":
            raise
        return None


def _manifest_of(project):
    """The project's manifest from the worker's own synced checkout of its code repository."""
    from beeverforge.adapters.forge.registry import clone_url_for, repo_of
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.loader import load_manifest, load_manifest_base_branch
    from beeverforge.runtime.repo_cache import RepoCache

    token = forge_token_for(project) or deployment_forge_token(project) or ""
    path = RepoCache().sync(f"{project.name}-techlead-manifest",
                            clone_url_for(project, repo_of(project), token=token),
                            load_manifest_base_branch(project, default=""))
    if path is None:
        raise RuntimeError("could not reach the repository to read its manifest")
    return load_manifest(project.model_copy(update={"repo_path": str(path)}))


def judge(project, cards, *, tracker=None, language: str | None = None,
          siblings=None, judged: set[str] | None = None) -> tuple[dict[str, NotReady | None], bool]:
    """`({ref: NotReady | None}, asked)` -- the start check of every one of `cards` (contract
    `Ticket`s): None for a card nothing blocks, a `NotReady` for one that cannot start.

    `asked` is False when the readiness module is absent: nothing is then known to stop, and the
    caller says the verdict was not asked, never that every card is ready. A card whose check
    raised is logged and LEFT OUT of the answer -- "could not ask" is not a verdict, and a false
    alarm here is a message to a person. `siblings` are the cards read as the card's neighbours (the
    queue, for a card about to join it); they default to `cards`.
    `tracker` is taken and not read since #1025: it read the state of the cards a criterion
    names, for a refusal that no longer exists — what a card waits for is its own decision.
    `judged`, when given, is filled with the refs whose verdict is CONCLUSIVE: a card the check
    blocked, or one it cleared with the project's gates known. A card whose check raised, or that
    was cleared without the gates (the manifest could not be read), is not in it: a caller that
    says "ready to start", or settles a conversation on "no longer blocked", must not read a round
    that could not judge as a round that cleared the card."""
    module = _readiness_module()
    if module is None:
        return {}, False
    blocking_kinds = getattr(module, "START_BLOCKS", frozenset())
    # THE PROJECT'S BLOCKING GATES, so a criterion no check can run is judged (a layout card in a
    # project with no browser gate). A manifest that cannot be read leaves them UNJUDGED (None),
    # said in the log -- never read as a project with no gates at all.
    gates = None
    if cards and hasattr(module, "gates_of"):
        try:
            gates = module.gates_of(_manifest_of(project))
        except Exception as exc:  # noqa: BLE001 -- see above
            log.warning("could not read the manifest of %s for its gates (%s) -- the queue is "
                        "judged without them", getattr(project, "name", "?"), str(exc)[:160])
    around = list(siblings) if siblings is not None else list(cards or [])
    out: dict[str, NotReady | None] = {}
    for card in cards or []:
        try:
            found = module.readiness(card, around, gates=gates, builder_reach=None)
            blocking = [p for p in found if p.kind in blocking_kinds]
            ref = str(card.id).lstrip("#")
            out[ref] = (NotReady(ref=ref, title=str(getattr(card, "title", "") or ""),
                                 reason=module.start_reason(blocking, language),
                                 kinds=tuple(p.kind for p in blocking),
                                 about=tuple(tuple(p.refs) for p in blocking))
                        if blocking else None)
            if judged is not None and (blocking or gates is not None
                                       or not hasattr(module, "gates_of")):
                judged.add(ref)
        except Exception as exc:  # noqa: BLE001 -- see the docstring
            log.warning("could not ask whether queued card %s is ready (%s) -- it is left out of "
                        "what will stop", getattr(card, "id", "?"), str(exc)[:160])
    return out, True


def queue_not_ready(project, cards, *, tracker=None, language: str | None = None,
                    judged: set[str] | None = None) -> list[NotReady]:
    """The queued `cards` (contract `Ticket`s) that fail the start check, with its sentence.

    `[]` when the readiness module is absent (`judge`); `judged` is filled as `judge` fills it."""
    verdicts, _asked = judge(project, cards, tracker=tracker, language=language, judged=judged)
    return [v for v in verdicts.values() if v is not None]


# -- the queue ----------------------------------------------------------------------------------

def todo_cards(project, *, tracker=None) -> tuple[list | None, str]:
    """`(the cards in TO-DO as contract Tickets, "")`, or `(None, why)` when the board or a card
    could not be read. The refs come from the same board read the rounds use for the idle floor."""
    from beeverforge.credentials import deployment_tracker_token, tracker_token_for
    from beeverforge.product.board import read_board, stages_for
    from beeverforge.product.queue import readiness as board_readiness

    try:
        token = tracker_token_for(project) or deployment_tracker_token(project) or None
        tickets, error = read_board(project, token=token)
        if error:
            return None, str(error)[:200]
        refs = [str(n) for n in board_readiness(
            tickets, stages=stages_for(project, tickets, token=token)).todo]
    except Exception as exc:  # noqa: BLE001 -- said as a gap, never as an empty queue
        log.warning("could not read the TO-DO queue of %s (%s)", getattr(project, "name", "?"),
                    str(exc)[:160])
        return None, f"the board could not be read ({str(exc)[:120]})"
    if tracker is None:
        from beeverforge.techlead.conversation import tracker_for

        try:
            tracker = tracker_for(project)
        except Exception as exc:  # noqa: BLE001 -- said as a gap, never as an empty queue
            log.warning("could not reach the tracker of %s for its queue (%s)",
                        getattr(project, "name", "?"), str(exc)[:160])
            return None, f"the tracker could not be reached ({str(exc)[:120]})"
    if tracker is None:
        return None, "the tracker could not be reached"
    cards, missed = [], 0
    for ref in refs[:QUEUE_CAP]:
        try:
            card = tracker.get_ticket(ref)
            # UNDER THE REFERENCE THE QUEUE HOLDS IT BY: on a board of two repositories a tracker
            # may answer `acme/web#4` as `#4`, which is the default repository's card
            cards.append(card if "/" not in ref or "/" in str(card.id)
                         else card.model_copy(update={"id": ref}))
        except Exception as exc:  # noqa: BLE001
            missed += 1
            log.info("could not read queued card %s (%s)", ref, str(exc)[:120])
    if missed and not cards:
        return None, f"none of the {missed} queued cards could be read"
    why = f"{missed} queued card(s) could not be read and are not listed" if missed else ""
    if len(refs) > QUEUE_CAP:
        why = (why + "; " if why else "") + f"only the first {QUEUE_CAP} of {len(refs)} are listed"
    return cards, why


def _waits(card) -> list[str]:
    from beeverforge.runtime.waits import waits_of

    return waits_of(card)


def _shown(ref) -> str:
    """A card as a person writes it: `#146`, `acme/web#4`, and a Jira key bare (`DAR-7`)."""
    from beeverforge.contracts.refs import ref_label

    return ref_label(ref)


def render_queue(cards, verdicts: dict[str, str], *, why: str = "",
                 verdict_asked: bool = True, judged: set[str] | None = None) -> str:
    """The TO-DO queue, in order, each card with its start verdict -- or the gap that says the
    queue could not be read (never an empty queue).

    `judged` (from `queue_not_ready`) names the cards the check reached a verdict on; a card
    outside it is "not checked", never "ready to start". None: every card asked counts as judged."""
    if cards is None:
        return ("# The TO-DO queue\n\nThe queue could not be read"
                + (f": {why}" if why else "") + ". This is NOT an empty queue.\n")
    lines = ["# The TO-DO queue", "",
             "In the order the factory takes them, with whether each can start.", ""]
    if not verdict_asked:
        lines += ["(The start check is not available on this deployment, so no card below is "
                  "known to be ready or not.)", ""]
    if not cards:
        lines.append("Nothing is queued.")
    for card in cards:
        ref = str(card.id).lstrip("#")
        said = verdicts.get(ref)
        verdict = (f"WILL STOP AT ITS START -- {said}" if said
                   else "readiness not checked" if not verdict_asked
                   else "ready to start" if judged is None or ref in judged
                   else "readiness not checked: the start check could not be completed for it")
        waits = _waits(card)
        tail = f"; waits for {', '.join(_shown(w) for w in waits)}" if waits else ""
        lines.append(f"- {_shown(ref)} {getattr(card, 'title', '')}: {verdict}{tail}")
    if why:
        lines += ["", f"Note: {why}."]
    return "\n".join(lines) + "\n"


#: WHAT THE TECH LEAD KNOWS ABOUT A WAIT, said above every list of them (#1025): a wait is a
#: decision with a cause, and the door that changes it is a person's — never the factory's owner.
_WAITS_ARE_DECISIONS = (
    "A card waits only for the cards its decision names (`depends_on` on the card) -- never for a "
    "card its text merely mentions. Each wait below says who decided it, when and from which "
    "sentence. When somebody says a wait is wrong (\"this card does not wait for that one\"), "
    "tell them how to change it: a product admin says it to the product owner, which records it "
    "with `product_correct_split` (`depends_on=none` for no card, or the list of cards), on any "
    "card not started. Never send them to the factory's owner or an operator for this.")


def render_edges(cards) -> str:
    """What waits for what — each card's decision (`depends_on`), with who decided it, when, from
    which sentence and how to change it (#1025); a card its text only names is no wait."""
    from beeverforge.runtime.waits import cause

    if cards is None:
        return ("# What waits for what\n\nThe queue could not be read, so what waits for what is "
                "not known. This is NOT 'nothing waits'.\n")
    lines = ["# What waits for what", "", _WAITS_ARE_DECISIONS, ""]
    edges = 0
    for card in cards:
        waits = _waits(card)
        if not waits:
            continue
        edges += 1
        ref = _shown(str(card.id).lstrip("#"))
        why = getattr(card, "waits_decided", None)
        lines.append(f"- {ref} waits for {', '.join(_shown(w) for w in waits)} and starts by "
                     "itself once " + ("they are" if len(waits) > 1 else "it is") + " delivered. "
                     + cause(why, card=ref, waits_for=waits, language="en"))
    if not edges:
        lines.append("No queued card waits for another.")
    return "\n".join(lines) + "\n"


def render_holds(parked: list[dict], queued: list[str], *, why: str = "") -> str:
    """What each stop holds behind it: the lane carries one job, so every queued card waits behind
    every card that stopped."""
    lines = ["# What each stop holds behind it", ""]
    if not parked:
        lines.append("Nothing is stopped, so nothing is held.")
    for job in parked:
        lines.append(f"- {_shown(job.get('issue', '?'))} {job.get('title', '')} is stopped, "
                     f"waiting on {job.get('waiting') or 'a person'}; it holds {len(queued)} "
                     f"queued card(s) behind it"
                     + (f": {', '.join(_shown(q) for q in queued[:12])}" if queued else ""))
    if why:
        lines += ["", f"Note: {why}."]
    return "\n".join(lines) + "\n"


# -- the product's record -----------------------------------------------------------------------

_NOT_READ = ("the product's record (requirements, decisions, documents) could not be read -- this "
             "is NOT 'the product recorded nothing'")


def _product_context(project):
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.product.loader import load_product_context

    token = forge_token_for(project) or deployment_forge_token(project) or None
    return load_product_context(project, token=token)


def product_record_for(project) -> tuple[Path | None, list[str]]:
    """`(a temp directory holding the product's record, gaps)`, mounted like the knowledge bundle.

    A product that is off, or a project with none, is `(None, [])`: nothing was attempted, so
    nothing failed. A read that failed is `(None, [a gap that says it is not an absence])`.
    The caller discards the directory with `discard_record`."""
    try:
        ctx = _product_context(project)
        if not getattr(ctx, "available", False) or not getattr(ctx, "docs_path", ""):
            return None, []
        base = Path(ctx.docs_path)
        wanted = [str(getattr(ctx, "requirements_dir", "") or "requirements").strip("/"),
                  *_RECORD_DIRS]
        into = Path(tempfile.mkdtemp(prefix="beeverforge-record-"))
        copied = 0
        for name in dict.fromkeys(wanted):
            src = base / name
            if src.is_dir():
                shutil.copytree(src, into / name, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns(".git"))
                copied += 1
        if not copied:
            shutil.rmtree(into, ignore_errors=True)
            return None, []
        return into, []
    except Exception as exc:  # noqa: BLE001 -- a missing record costs the record, never the answer
        log.warning("could not mount the product's record for %s (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
        return None, [_NOT_READ]


def discard_record(path: Path | None) -> None:
    if path is not None and Path(path).name.startswith("beeverforge-record-"):
        shutil.rmtree(path, ignore_errors=True)
