"""A stop nobody answered ends with words, and the card stays with the people (ADR-0065).

A stopped job was given up after three days, and any job at twenty-one, without a word: the card
kept its column with nothing behind it, whoever asked for it heard nothing, and what the job had
written for the product went with it. Now each is said twice, once each time: a day before, with the
date; and when it ends, where the work is and how it goes on.

THE CARD'S OWN DOOR SAYS IT (ADR-0055): a `parked` transition that leaves the card where it is, with
one comment, and tells whoever asked for it when the stop is theirs to answer. The transition's id
is the stop's, so the job and the hourly round can both say it and it is said once. The job tells
the operators' line.

NOTHING PUTS THE CARD BACK IN THE BACKLOG. It waits with the people, and an answer starts a new job
that goes on from the kept work (`kept.py`, `catalog._back_to_the_queue`).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from beeverforge.contracts.run import KeptWork
from beeverforge.lifecycle.table import LEFT_UNANSWERED as LEFT
from beeverforge.runtime.temporal.io import StopEndsInput

log = logging.getLogger("beeverforge.unanswered")

#: The longest the stop's own words are quoted on the card.
_WHY = 400


def say(project, inp: StopEndsInput, *, tracker=None, only_if_held: bool = False) -> str:
    """Say that the stop's job ends, or that it ended, on the card and to whoever asked for it; when
    it ended, keep its work first. Returns the sentence for the operators' line, "" when this was
    said already or the card is not to be told. A card that could not be told is said in the log by
    name. `only_if_held` is the hourly round's: a card somebody moved on since is left alone."""
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.lifecycle.table import ANSWER_BY, JOB_ENDED
    from beeverforge.product.voice import when_said
    from beeverforge.techlead.voice import NARRATION
    from beeverforge.techlead.voice import say as words

    if only_if_held and not _still_held(project, inp, tracker):
        return ""
    language = getattr(project, "language", None)
    why = _first_line(inp.note) or words(NARRATION, "stop.no-reason", language)
    until = when_said(inp.until, language)
    if inp.ended:
        kept = _kept(project, inp, language)
        text = words(NARRATION, "stop.ended.release" if inp.released is False else
                     "stop.ended.time" if inp.by_time else "stop.ended", language, why=why,
                     kept=kept)
        log.warning("BEEVERFORGE_STOP_ENDED_UNANSWERED %s #%s — its job ended with no answer; the "
                    "card stays with the people", project.name, inp.issue)
    else:
        text = words(NARRATION, "stop.ends", language, why=why, until=until)
    facts = {"job_state": inp.state, "note": text, "until": inp.until, "ended": inp.ended,
             **({} if inp.operators_only else {"tell": JOB_ENDED if inp.ended else ANSWER_BY})}
    if inp.ended and inp.released is not False:
        facts[LEFT] = {"at": datetime.now(UTC).isoformat(), "why": why,
                       "branch": inp.work.branch if inp.work else ""}
    moved = transition(project, inp.issue, CardEvent.PARKED, by="the workflow", facts=facts,
                       tracker=tracker, event_id=stop_id(inp))
    if moved.refused:
        log.info("BEEVERFORGE_STOP_UNSAID %s #%s — the card's door did not take it (%s)",
                 project.name, inp.issue, moved.refused[:160])
    if moved.replayed:
        return ""
    return words(NARRATION, "stop.ended.notice" if inp.ended else "stop.ends.notice", language,
                 issue=inp.issue, why=why, until=until)


def keep_what_a_skip_leaves(project, inp: StopEndsInput) -> str:
    """A person set the card aside: the documents its job had written are kept where a stopped
    card's work is kept, and what is said of it is returned for the card's comment. Nothing else is
    said or moved here: the skip settles the card itself."""
    from beeverforge.techlead.voice import NARRATION
    from beeverforge.techlead.voice import say as words

    return words(NARRATION, "stop.skipped.kept", getattr(project, "language", None),
                 kept=_kept(project, inp, getattr(project, "language", None)))


def _still_held(project, inp: StopEndsInput, tracker) -> bool:
    """Whether the card still stands where its job left it, and this was not said of it already."""
    from beeverforge.lifecycle import State
    from beeverforge.lifecycle.ports import Ports
    from beeverforge.runtime import endings

    history = endings.history_of(project, inp.issue)
    if history is not None and history.by_event_id(stop_id(inp)) is not None:
        return False
    seen = Ports(project, tracker=tracker).seen(inp.issue)
    return seen.state in (State.RUNNING, State.WAITING_ON_A_PERSON)


def stop_id(inp: StopEndsInput) -> str:
    """The id of one telling of one stop, whoever says it."""
    return f"stop-{'ended' if inp.ended else 'ends'}-{inp.run}-{inp.stop}"


def left(history) -> dict:
    """What the card's record says when its last job ended with no answer and nothing has moved the
    card since — `{}` for any other card."""
    move = getattr(history, "latest_move", None)
    said = (getattr(move, "facts", None) or {}).get(LEFT)
    return dict(said) if isinstance(said, dict) else {}


def _first_line(note: str) -> str:
    said = " ".join(str(note or "").strip().split("\n\n", 1)[0].split())
    return said if len(said) <= _WHY else said[:_WHY].rstrip() + "…"


def _kept(project, inp: StopEndsInput, language) -> str:
    """Keep what the job had done and say where it is: the factory's own copy for the next job, and
    what a person can open — the pull request, the card's branch, the documents on a branch of the
    product's context repository."""
    from beeverforge.runtime import kept
    from beeverforge.techlead.voice import NARRATION
    from beeverforge.techlead.voice import say as words

    work = inp.work or KeptWork()
    said: list[str] = []
    if inp.pr_url:
        said.append(words(NARRATION, "stop.kept.pull-request", language, pr=inp.pr_url))
    elif _on_the_forge(project, inp.issue):
        said.append(words(NARRATION, "stop.kept.branch", language, branch=work.branch))
    if work.documents:
        paths = ", ".join(f"`{d.path}`" for d in work.documents)
        where = _documents_on_a_branch(project, inp, work)
        said.append(words(NARRATION, "stop.kept.documents" if where else
                          "stop.kept.documents-here", language, paths=paths, where=where))
    if inp.released is not False:
        written = kept.keep(project.name, inp.issue, work)
        if not written and not inp.pr_url:
            said.append(words(NARRATION, "stop.kept.not", language))
    return " ".join(said) or words(NARRATION, "stop.kept.nothing", language)


def _on_the_forge(project, issue: str) -> bool:
    """Whether the card's branch is on the forge. One that could not be read is not said to be."""
    from types import SimpleNamespace

    from beeverforge.runtime import endings

    return bool(endings._branch_tip(project, SimpleNamespace(id=issue)))


def _documents_on_a_branch(project, inp: StopEndsInput, work: KeptWork) -> str:
    """Put the documents the job had written on a branch of their own in the product's context
    repository, for a person to read and take: never on its main line, which holds what was
    accepted. Returns where, as the card says it, or ""."""
    from beeverforge.contracts.refs import canonical_ref, ref_label
    from beeverforge.product import semaphore
    from beeverforge.product.authoring import file_delivered_documents
    from beeverforge.runtime.product_material import docs_repo_of

    docs = docs_repo_of(project)
    if not docs:
        return ""
    bare = canonical_ref(inp.issue).rsplit("#", 1)[-1]
    branch = f"beeverforge/{bare}-kept-{datetime.now(UTC):%Y%m%d%H%M}"
    try:
        from beeverforge.adapters.forge.registry import clone_url_for
        from beeverforge.credentials import deployment_forge_token, forge_token_for

        token = forge_token_for(project) or deployment_forge_token(project) or ""
        with semaphore.held(project, timeout=semaphore.TIMEOUT_SECONDS):    # as every push there
            done = file_delivered_documents(
                docs_repo=docs, clone_url=clone_url_for(project, docs, token=token),
                documents={d.path: d.text for d in work.documents}, to=branch,
                message=f"{ref_label(inp.issue)}: what its job had written when it ended with no "
                        f"answer\n\nKept for whoever goes on with the card. Not accepted.",
                base=getattr(project.product, "docs_branch", "") or "main",
                language=str(getattr(project, "language", "") or "") or None)
    except Exception as exc:  # noqa: BLE001 — the factory's own copy stands; said by name
        log.warning("BEEVERFORGE_DOCUMENTS_NOT_SHOWN %s #%s (%s)", project.name, inp.issue,
                    str(exc)[:200])
        return ""
    if not done.ok:
        log.warning("BEEVERFORGE_DOCUMENTS_NOT_SHOWN %s #%s (%s)", project.name, inp.issue,
                    done.detail[:200])
        return ""
    return f"`{docs}`" if done.existed else f"`{docs}`, `{branch}`"
