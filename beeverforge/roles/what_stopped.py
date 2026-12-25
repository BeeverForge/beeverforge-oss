"""WHAT STOPPED WITH NO JOB ON IT, read for the Tech Lead's session (#1294, #1296): a deploy that
went red after the merge, a main line that is red, a notice a role raised.

A JOB SAYS ITSELF THAT IT STOPPED (`wakes.stops`). These say nothing to anybody: a merged card's job
is over when its deploy fails, the main line belongs to no card, and a notice was written for
people. Each was found by whoever happened to look, hours or days later.

THE FACTS ARE WHOLE, so that the session does not begin by asking what happened: the run, the stage
that failed, the commit, the lines of the log that say why. They are read when the stop is TOLD, not
at every look (`with_the_run`).

WHAT COULD NOT BE READ IS SAID (None), never "nothing is red": what is kept of those stops then
stays as it was.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta

from beeverforge.roles.wakes import (
    AGAIN_SLOW,
    ANSWER,
    DEPLOY,
    MAIN,
    MOST_SLOW,
    NOTICE,
    SETUP,
    Wake,
)
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.roles")

#: How much of the lines a failing step printed is told.
LINES_TOLD = 2500

#: How long an operator's answer is told for, where no turn of the session's ran.
ANSWER_FORGOTTEN = timedelta(days=2)

#: How many of the branch's latest runs a look reads: enough to see where each pipeline went red.
RUNS_READ = 60


# ── a deploy that went red after the merge ────────────────────────────────────────────────

def red_deploys(project, cards: Mapping[str, object], live: Iterable[str],
                watched: Callable[[str], bool]) -> list[Wake] | None:
    """The merged cards their watched deploy left undelivered (`lifecycle.reading`): the watch
    parked them, or died without a word. One wake for each time the watch said so, so a run that is
    run again and fails again is told again, and one that stands is not told for ever. `live` are
    the cards a job holds, `watched` whether a watch runs for a card now: it is then being read, and
    the stop is kept and not told."""
    from beeverforge.lifecycle import reading, record
    from beeverforge.product.blockers import _unwatched_by_now

    try:
        histories = record.cards(record.keyed_sink(), str(getattr(project, "name", "") or ""))
    except record.Unrecordable:
        return []               # a deployment that keeps no record watches no deploy by it
    except Exception as exc:  # noqa: BLE001 — said; what is kept of these stops stays
        log.warning("BEEVERFORGE_TECHLEAD_RECORD_UNREAD project=%s (%s)",
                    getattr(project, "name", "?"), str(exc)[:200])
        return None
    found, held = [], set(live)
    for card, history in histories.items():
        if card in held or card not in cards:
            continue
        if reading.held_by_its_deploy(history):
            park = reading.its_own_park(history)
            at, why = park.ts, str(park.facts.get("reason") or park.facts.get("note") or "")
        elif reading.merged_unconfirmed(history) and _unwatched_by_now(history):
            at = str(getattr(history.latest_move, "ts", "") or "")
            why = "whoever watched it died without a word"
        else:
            continue
        stop = deploy_wake(card, str(getattr(cards[card], "title", "") or ""),
                           reading.deploy_evidence(history), at=at, why=why,
                           told=not reading.with_the_tech_lead(history))
        found.append(replace(stop, hold=True) if watched(card) else stop)
    return found


def deploy_wake(card: str, title: str, deploy: Mapping, *, at: str, told: bool,
                why: str = "") -> Wake:
    """One red deploy as it is told. `told`: people were told of it already, before the session."""
    from beeverforge.adapters.forge.base import run_id_of

    url = str(deploy.get("run_url") or "")
    run = str(deploy.get("run") or "") or run_id_of(url)
    if deploy.get("status") in ("pending", "running"):
        # THE RUN'S OWN HOUR, or none: the hour of the telling is not when it started
        since = deploy.get("at") or deploy.get("since") or ""
        since = f", since {since}" if since else ""
        return Wake(key=f"{DEPLOY}{card}:{run or at}", card=card, run=run, again=AGAIN_SLOW,
                    most=MOST_SLOW, text=(
                        f"The change of card #{card} “{title}” is merged, and the deploy that "
                        f"brings it live is still running{since}: it is the change's own "
                        f"run, not a later one, and it has not failed. `finish` has it watched to "
                        f"its end; a deploy that runs for as long as this project's pipeline "
                        f"takes is not hung."
                        + (f"\nThe run: {url}" if url else "")))
    said = [f"The change of card #{card} “{title}” is merged, and the deploy that brings it live "
            + ("failed" if deploy.get("status") == "failure" else "was never seen to go green")
            + ": the card is not delivered, and the cards that wait for it do not start."
            + ("" if told else " No person was told: it is yours first, and one is told if you "
               "cannot settle it.")]
    if why:
        said.append(f"What the factory wrote about it: {why[:600]}")
    if url:
        said.append(f"The run: {url}")
    if deploy.get("stage"):
        said.append(f"The stage that failed: {deploy['stage']}")
    if deploy.get("excerpt"):
        said.append(f"The lines that say why:\n{str(deploy['excerpt'])[-LINES_TOLD:]}")
    return Wake(key=f"{DEPLOY}{card}:{run or at}", card=card, run=run, text="\n".join(said),
                again=AGAIN_SLOW, most=MOST_SLOW)


# ── a main line that is red ───────────────────────────────────────────────────────────────

def red_pipelines(runs: Iterable[Mapping]) -> list[dict]:
    """The pipelines of a branch whose newest finished run failed, from its runs newest first: the
    newest failed run of each, with `since`, the run where it went red, and `running`, whether a
    newer one runs now."""
    seen: dict[str, dict] = {}
    for run in runs:
        name, status = str(run.get("name") or ""), str(run.get("status") or "")
        here = seen.setdefault(name, {"running": False, "red": None, "over": False})
        if here["over"] or status == "cancelled":
            continue
        if status == "pending":
            here["running"] = here["running"] or here["red"] is None
        elif status == "failure":
            here["red"] = here["red"] or dict(run)
            here["red"]["since"] = run
        else:
            here["over"] = True
    return [{**here["red"], "name": name, "running": here["running"]}
            for name, here in seen.items() if here["red"]]


#: The base branch of each project, with when it was read: the manifest that names it is read from a
#: checkout brought up to date, which is not done at every look.
_BRANCHES: BoundedDict[str, tuple[float, str]] = BoundedDict(256)
_BRANCH_KEPT = 3600.0


def _the_base_branch(project) -> str:
    from beeverforge.loader import load_manifest_base_branch
    from beeverforge.techlead import sight

    name = str(getattr(project, "name", "") or "")
    at, kept = _BRANCHES.get(name, (0.0, ""))
    if kept and time.monotonic() - at < _BRANCH_KEPT:
        return kept
    branch = load_manifest_base_branch(project, default="") or str(
        getattr(sight._manifest_of(project), "base_branch", "") or "main")
    _BRANCHES[name] = (time.monotonic(), branch)
    return branch


def red_in_the_box(project) -> list[Wake]:
    """The tests a proof of the box found red on the base (`orchestrator/base_red_hold.py`), which
    no card carries the blame for and every card runs: one stop until a proof finds them green."""
    from beeverforge.orchestrator import base_red_hold

    hold = base_red_hold.load(str(getattr(project, "name", "") or ""))
    if hold is None:
        return []
    return [Wake(
        key=f"{MAIN}box:{hold.raised_at}", again=AGAIN_SLOW, most=MOST_SLOW,
        text=(f"The main line is red: these tests fail on it, in the checks every card runs: "
              f"{', '.join(hold.tests[:20])}. Seen on the commit "
              f"{', '.join(sorted({r.base[:12] for r in hold.reds if r.base})) or '?'}, by the "
              f"card(s) {', '.join(hold.cards) or '-'}. No card carries the blame for them. "
              f"The card that repairs the main line goes first."))]


def red_setup(project) -> list[Wake]:
    """The project's setup, failing on the main line itself (`runtime/broken_setup.py`): one stop of
    its own while it stands, with the command and its last lines, and no card is held for it."""
    from beeverforge.runtime import broken_setup

    broken = broken_setup.current(str(getattr(project, "name", "") or ""))
    if not broken:
        return []
    return [Wake(
        key=f"{SETUP}{broken_setup.key_of(broken['command'])}:{broken.get('at')}",
        again=AGAIN_SLOW, most=MOST_SLOW,
        text=(f"The project's setup fails on the main line itself, with no card's change in it, so "
              f"every change read again is held by it and none is at fault. The command: "
              f"`{broken['command']}`\nIts last lines:\n"
              f"{str(broken.get('tail') or '')[-LINES_TOLD:]}"
              f"\nFind the cause: if it passes by itself, run it again; else write the card that "
              f"repairs it and put it first."))]


def red_main(project, *, but: Iterable[str] = ()) -> list[Wake] | None:
    """What is red on the project's base branch: each pipeline whose newest run there failed. KEYED
    BY WHERE IT WENT RED, so it is one stop for as long as it stays red, however many changes land
    on it. `but` are the runs a red deploy of a card is told with already."""
    from beeverforge.adapters.forge.base import runs_on_of
    from beeverforge.adapters.forge.registry import build_forge

    found = []
    try:
        branch = _the_base_branch(project)
        runs = runs_on_of(build_forge(project), branch=branch, limit=RUNS_READ)
    except Exception as exc:  # noqa: BLE001 — said; what is kept of these stops stays
        log.warning("BEEVERFORGE_TECHLEAD_MAIN_UNREAD project=%s (%s)",
                    getattr(project, "name", "?"), str(exc)[:200])
        runs = None
    if runs is None:
        return None
    told = {str(run) for run in but if run}
    for red in red_pipelines(runs):
        if str(red.get("id") or "") in told:
            continue
        since = red["since"]
        found.append(Wake(
            key=f"{MAIN}{red['name']}:{since.get('id')}", run=str(red.get("id") or ""),
            hold=bool(red["running"]), again=AGAIN_SLOW, most=MOST_SLOW,
            text=(f"The main line ({branch}) is red: the pipeline “{red['name']}” failed on the "
                  f"commit {str(red.get('sha') or '?')[:12]}: {red.get('url') or ''}\n"
                  f"It went red on the commit {str(since.get('sha') or '?')[:12]} "
                  f"({since.get('at') or 'at an unknown hour'}).\nEvery change from here is "
                  f"built on it. Find the cause: run it again if it passes by itself, else write "
                  f"the card that repairs it and put it first.")))
    return found


def with_the_run(project, stop: Wake) -> Wake:
    """`stop` with what its run says of why it failed, read now: the stage, where to read it, the
    lines that tell, and for a card's deploy its merge commit. As it was when nothing could be
    read."""
    if not stop.run:
        return stop
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.namespace import job_branch
    from beeverforge.runtime.failure_evidence import read_deploy_failure
    from beeverforge.runtime.job_branch import prefix_of

    said = []
    try:
        forge = build_forge(project)
        if stop.key.startswith(DEPLOY):
            pr = forge.pr_for_head(job_branch(stop.card.rpartition("#")[2],
                                              prefix=prefix_of(project, stop.card)))
            if sha := (forge.merge_commit_sha(pr=pr) if pr else ""):
                said.append(f"Its merge commit: {sha}")
        why = read_deploy_failure(forge, run=stop.run) or {}
    except Exception as exc:  # noqa: BLE001 — told with what is known
        log.info("what run %s of %s says could not be read (%s)", stop.run,
                 getattr(project, "name", "?"), str(exc)[:160])
        why = {}
    if why.get("stage") and str(why["stage"]) not in stop.text:
        said.append(f"The stage that failed: {why['stage']} {why.get('url') or ''}".rstrip())
    if why.get("excerpt") and str(why["excerpt"])[-200:] not in stop.text:
        said.append(f"The lines that say why:\n{str(why['excerpt'])[-LINES_TOLD:]}")
    return replace(stop, text="\n".join([stop.text, *said])) if said else stop


# ── a notice a role raised ────────────────────────────────────────────────────────────────

def answered_notices(project, now: datetime) -> list[Wake] | None:
    """What the operators answered to the notices the session raised, each told ONCE and to nobody
    else (`quiet`): the notice is closed by the answer, so it is no stop any more, and what it held
    stood still until a person wrote to the product role (#1632)."""
    from beeverforge.ops import notice

    try:
        rows = notice.answered_to_the_session(project, since=(now - ANSWER_FORGOTTEN).isoformat())
    except Exception as exc:  # noqa: BLE001 — said; what is kept of these stays
        log.warning("BEEVERFORGE_TECHLEAD_ANSWERS_UNREAD project=%s (%s)",
                    getattr(project, "name", "?"), str(exc)[:200])
        return None
    found = []
    for one in rows:
        card = str(one.get("card") or "").lstrip("#")
        found.append(Wake(
            key=f"{ANSWER}{one['id']}", card=card, quiet=True, most=1,
            text=(f"The people who run the factory answered your notice {one['id']}"
                  + (f", about card #{card}" if card else "") + ": "
                  + ("they say it is mended." if one["resolved"] else
                     "they say it is not theirs to mend.")
                  + f"\nWhat you had told them: {one.get('seen') or '(it does not say)'}\n"
                  f"Look whether it is so, and go on from there: what it held is still where it "
                  f"was.")))
    return found


def open_notices(project) -> list[Wake] | None:
    """The technical notices nobody answered, each as work of the session's: the ones it has before
    any person, and the ones people were told of."""
    from beeverforge.ops import notice

    try:
        rows = notice.for_the_tech_lead(project)
    except Exception as exc:  # noqa: BLE001 — said; what is kept of these stops stays
        log.warning("BEEVERFORGE_TECHLEAD_NOTICES_UNREAD project=%s (%s)",
                    getattr(project, "name", "?"), str(exc)[:200])
        return None
    found = []
    for one in rows:
        card = str(one.get("card") or "")
        found.append(Wake(
            key=f"{NOTICE}{one['id']}", card=card,
            text=(f"The notice {one['id']} is open since {str(one.get('at') or '?')[:16]}"
                  + (f", about card #{card}" if card else "") + ". "
                  + ("No person was told of it: it is yours first." if one["first"] else
                     "The people who run the factory were told of it, and nobody answered.")
                  + f"\nWhat was seen: {one.get('seen') or '(it does not say)'}\n"
                  f"Find out whether it is still so, and mend it. Then `answer_notice` with what "
                  f"you did; or, when only somebody else can, `pass_on_notice` saying what they "
                  f"must do.")))
    return found
