"""THE TOOLS OF THE TECH LEAD: what one continuing session of it can do to a stopped card, each a
thin function over an act the platform already has, with the limit that makes it safe in front of it
(`roles/limits.py`, ADR-0061).

NO SECOND IMPLEMENTATION OF AN ACT. Every act goes through the action catalogue
(`actions.perform`) under the Tech Lead's own name (`techlead.loop.tech_lead_actor`, with the
product area as well, since queueing and sending a card back are the product's rows), or through
the module the product role already writes with (`product_tools`). What is added here is the rule
that holds when a MODEL is the one asking, and one sentence on the card saying what was done and
why: a person who opens a card the Tech Lead handled reads it in their own language, from the
table below.

THE LIMITS LIVE IN THE TOOLS (`limits.py`), counted from a record on the desk's home, so a session
that lost its memory is held to the same count. A refusal says what to do instead, and is raised
before anything is written.

THE BENCH (`take`, `hand_in`). The Tech Lead mends a change with its own hands in a folder of its
own, which holds THE FILES AND NOTHING ELSE. Git's own folder stays on the platform's side, where
the session writes nothing: a repository's configuration can name programs that git then runs, so
git never reads one a session could have written. No credential goes near either: the forge's
address is an argument of the fetch and of the push, no remote is configured, and the fetch writes
no `FETCH_HEAD` (which records the address it read from). A push goes only to the branch of the
card's own open change, with a lease on the head that was taken; a head that moved since is refused
with nothing pushed. The job that holds the card is told before the push, and what was pushed is
read by the reviewer like the push of any other pass: the Tech Lead's own reading of it is none.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from beeverforge import gitpin
from beeverforge.adapters.tracker.base import CardInWork
from beeverforge.observability.limits import cut
from beeverforge.product import card_changes, card_home, card_text
from beeverforge.roles import limits
from beeverforge.roles import product_tools as product
from beeverforge.roles.desk import Desk
from beeverforge.roles.tool import (
    NUMBER,
    TEXT,
    TEXTS,
    YES_OR_NO,
    Act,
    Done,
    Refused,
    Tool,
    arguments,
    said,
)
from beeverforge.roles.tools import PARTS as PRODUCT_PARTS
from beeverforge.techlead import session_stops

log = logging.getLogger("beeverforge.roles")

#: How long `wait_for_checks` waits at most, and how often it looks.
WAIT_AT_MOST = 2
WAIT_EVERY = 15

#: The words a person reads on a card the Tech Lead handled, by the project's language. Everything
#: after the sentence is the Tech Lead's own account (`why`), in whatever language it wrote it.
WORDS = {
    "en": {
        "reran": "I am running the failed checks again. {why}",
        "carried": "I let the stopped work go on. {why}",
        "gave_back": ("I sent this back to the builder for another pass. {why}\n\n"
                      "What I asked of it: {what}"),
        "corrected": "I corrected this card. {why}",
        "merged": "I let this change in. {why}\n\nWhat I checked myself:\n{checked}",
        "set_aside": ("I set this card aside so that it holds nothing up. {why}\n\n"
                      "What it needs to start again: {needed}"),
        "asked": "{question} I would pick: {pick}",
        "asked_with": "{question} I would pick: {pick}. What I found: {found}",
        "handed_in": "I brought this change up to date by hand. {why}",
        "tests": "I changed test files in this change, so a person must read them:\n{tests}",
        "loosens": ("My edit loosens the project's own checks, so a person must read it:\n"
                    "{what}"),
        "started": "I put this card in the queue. {why}",
        "taken": "I took this change to mend it by hand. {why}",
        "finished": "This change is merged and no job holds it: I took the card to its "
                    "delivery. {why}",
        "deploy": "I am running the deploy of this change again. {why}",
        "outside": "{what}\n\nWhere it shows: {evidence}\n\nWhat has to be done: {needed}",
    },
    "pt": {
        "reran": "Estou rodando de novo as verificações que falharam. {why}",
        "carried": "Deixei o trabalho parado continuar. {why}",
        "gave_back": ("Devolvi isto ao construtor para mais uma passada. {why}\n\n"
                      "O que pedi a ele: {what}"),
        "corrected": "Corrigi este cartão. {why}",
        "merged": "Deixei esta mudança entrar. {why}\n\nO que conferi eu mesmo:\n{checked}",
        "set_aside": ("Pus este cartão de lado para que ele não segure nada. {why}\n\n"
                      "O que ele precisa para recomeçar: {needed}"),
        "asked": "{question} Eu escolheria: {pick}",
        "asked_with": "{question} Eu escolheria: {pick}. O que encontrei: {found}",
        "handed_in": "Atualizei esta mudança à mão. {why}",
        "tests": "Mudei arquivos de teste nesta mudança, então uma pessoa precisa lê-los:\n{tests}",
        "loosens": ("Minha edição afrouxa as verificações do próprio projeto, então uma pessoa "
                    "precisa lê-la:\n{what}"),
        "started": "Coloquei este cartão na fila. {why}",
        "taken": "Peguei esta mudança para consertá-la à mão. {why}",
        "finished": "Esta mudança está integrada e nenhum job a segura: levei o cartão até a "
                    "entrega. {why}",
        "deploy": "Estou rodando de novo o deploy desta mudança. {why}",
        "outside": "{what}\n\nOnde se vê: {evidence}\n\nO que precisa ser feito: {needed}",
    },
}


def _say(desk: Desk, key: str, **params) -> str:
    language = str(getattr(desk.project, "language", "") or "en").lower()
    table = WORDS["pt"] if language.startswith("pt") else WORDS["en"]
    return table[key].format(**params)


# ── the seams: what a test replaces, and nothing else ───────────────────────────────────────────

def _forge(desk: Desk):
    from beeverforge.adapters.forge.registry import build_forge

    return build_forge(desk.project)


def _jobs(desk: Desk) -> list[dict] | None:
    """This project's jobs; None when they could not be read."""
    from beeverforge.techlead.conversation import jobs_read

    return jobs_read(desk.project)


def _manifest(desk: Desk):
    from beeverforge.techlead.sight import _manifest_of

    return _manifest_of(desk.project)


def _manifest_of_the_card(desk: Desk, ref: str):
    """The manifest of the repository the card's change goes into: the project's own for a card of
    its own repository, that other repository's for a card of another one."""
    from beeverforge.runtime.merge_asked import repository_of
    from beeverforge.techlead.sight import _manifest_of

    try:
        repo = repository_of(desk.project, ref)
    except Exception as exc:  # noqa: BLE001 — the merge is a person's, said
        raise Refused(f"Not merged: the repository of #{ref} could not be named "
                      f"({str(exc)[:160]}), "
                      f"so nobody can say which rules hold its merge.") from exc
    return _manifest_of(desk.project, repo) if repo else _manifest(desk)


def _the_job(desk: Desk, ref: str, word: str, **said):
    """One word with the job on a card (a function of `runtime/temporal/view.py`), on the process's
    standing loop (the hands run on a thread)."""
    from beeverforge.runtime.temporal import view
    from beeverforge.runtime.temporal.standing import from_a_thread

    async def asked():
        return await getattr(view, word)(await view.connect(), desk.project.name, ref, **said)

    return from_a_thread(asked)


def _as_read(desk: Desk, ref: str) -> dict:
    """What the job on the card knows of its change (`view.the_change_as_read`); {} when no job
    watches one."""
    return _the_job(desk, ref, "the_change_as_read") or {}


def _a_hand_on(desk: Desk, ref: str, was: str) -> bool:
    """The job on the card is told of a push before it is made (`view.a_hand_on_the_change`)."""
    return _the_job(desk, ref, "a_hand_on_the_change", was=was)


def _the_hand_off(desk: Desk, ref: str, was: str, tried: bool) -> None:
    _the_job(desk, ref, "the_hand_is_off", was=was, tried=tried)


def _actor():
    """The Tech Lead's own name, never a person's, in the areas its acts belong to: the floor
    (resume, skip, merge, adjust) and the product's rows (queueing, sending a card back)."""
    from beeverforge.actions.base import FLOOR, PRODUCT, Actor
    from beeverforge.policy.vocabulary import OPERATOR, REQUESTER

    return Actor(
        id="techlead", display="the Tech Lead", via="techlead", admin=True,
        roles=frozenset({OPERATOR, REQUESTER}), scopes=frozenset({FLOOR, PRODUCT}))


def _perform(desk: Desk, name: str, **params):
    """One act of the catalogue, on the process's standing loop (the hands run on a thread)."""
    from beeverforge import actions
    from beeverforge.runtime.temporal.standing import from_a_thread

    return from_a_thread(lambda: actions.perform(
        name, by=_actor(), project=desk.project.name, **params))


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


#: The acts whose answer is `ok` when the question was answered, and say in `data["ok"]` whether
#: the thing asked was done.
_DECIDING = frozenset({"product_ask_queue", "product_ask_reorder"})


def _act(desk: Desk, name: str, instead: str, **params) -> str:
    """An act of the catalogue, and what it answered; a refusal is raised in the role's terms, with
    what to do instead."""
    out = _perform(desk, name, **params)
    said_by = str(getattr(out, "message", "") or "")
    # THE QUEUE ACTS ANSWER `ok` WHATEVER THE TECH LEAD'S OWN DECISION WAS, and carry the decision
    # in `data["ok"]`: a card that was not queued is not said to be, nor written on the card
    declined = name in _DECIDING and (getattr(out, "data", None) or {}).get("ok") is False
    if not getattr(out, "ok", False) or declined:
        raise Refused(f"The factory did not do `{name}`: {cut(said_by, 4000)} Nothing was changed. "
                      f"{instead}")
    return said_by


# ── reading ─────────────────────────────────────────────────────────────────────────────────────

def _ref(desk: Desk, number: object, rows=None, *, may_be_none: bool = False) -> str:
    """THE CARD AS THE BOARD SPELLS IT. A number the model typed is looked up on the board first and
    the board's own spelling is used from there on: every count, every record and the branch name
    are keyed by it, so a second spelling (`12-2` for card 12's second change, `012`, `#12`) would
    be a second card with counts of its own, and a branch the card's own check accepts."""
    typed = str(number if number is not None else "").strip().lstrip("#").strip()
    if not typed and may_be_none:
        return ""
    cards = list(rows if rows is not None else product._board(desk))
    names = [str(t.number) for t in cards]
    if typed in names:
        return typed
    folded = [n for n in names if n.casefold() == typed.casefold()]
    if not folded and typed.isdigit():
        folded = [n for n in names if n.isdigit() and int(n) == int(typed)]
    if len(folded) == 1:
        return folded[0]
    raise Refused(f"There is no card `{typed[:40]}` on this board: say the card's number as "
                  f"`floor` lists it. Nothing was done.")


def _job(desk: Desk, ref: str) -> dict:
    """The card's latest job, ENDED OR NOT: what it came to is read from it."""
    return next((j for j in _jobs(desk) or [] if str(j.get("issue")) == ref), {})


def _held_by(desk: Desk, ref: str) -> dict:
    """The job that holds the card NOW. One that ended holds nothing: read as one that did, the
    card of a red deploy could be neither finished nor its deploy run again."""
    return next((j for j in _jobs(desk) or []
                 if str(j.get("issue")) == ref and j.get("status") == "running"), {})


def _where(desk: Desk, ref: str) -> tuple[str, str]:
    """`(repository, branch id)` of a card: a card of another repository of the product — named by
    its ref (`owner/name#3`), or kept beside it by its board — has its change IN THAT REPOSITORY
    (as `activities.delivered` reads it), on the branch `card_repo.branch_id` names; the project's
    own repository is `""`."""
    from beeverforge.runtime.card_repo import _is_default_repo, _ref_repo, branch_id

    repo, _bare = _ref_repo(desk.project, ref)
    return (("" if _is_default_repo(desk.project, repo) else repo),
            branch_id(desk.project, ref))


def _pr_of(desk: Desk, ref: str, job: dict) -> str:
    """The change's address: from the job's gate, else what the forge has for the card's own branch
    (`namespace.job_branch`), in the card's own repository and of the change the job is on (a
    park carries no address, and a later change has a name of its own). NEVER FROM A COMMENT: a
    comment may name another card's change."""
    from beeverforge.namespace import job_branch
    from beeverforge.runtime.job_branch import prefix_of

    url = str((job.get("action") or {}).get("pr_url") or job.get("pr_url") or "")
    if url:
        return url
    where, bare = _where(desk, ref)
    change = int((job.get("action") or {}).get("change") or 0)
    found = _forge(desk).pr_for_head(job_branch(bare, change=change,
                                                prefix=prefix_of(desk.project, ref)),
                                     **({"repo": where} if where else {}))
    if found is None:
        raise Refused(f"The forge could not say which change #{ref} has. Nothing was done. Try "
                      f"again; if it persists, platform_fault.")
    return str(found or "")


def _is_its_own(desk: Desk, ref: str, branch: str) -> bool:
    """Whether `branch` is one the platform gives to this card's changes: the first, or a later."""
    from beeverforge.runtime.card_repo import branch_of

    own = branch_of(desk.project, ref)
    return branch == own or re.fullmatch(re.escape(own) + r"-\d+", branch) is not None


def _checks_said(forge, pr: str) -> str:
    """The checks as the forge says them now, or why they could not be read."""
    try:
        rows = forge.pr_checks(pr=pr) or []
        head = (f"pull request {forge.pr_status(pr=pr)}; overall {forge.pr_ci_status(pr=pr)}; "
                f"can merge: {forge.mergeable_state(pr=pr)}")
        return head + "\n" + "\n".join(
            f"- {r.get('name')}: {r.get('bucket') or r.get('state')} {r.get('link') or ''}"
            for r in rows)
    except Exception as exc:  # noqa: BLE001 — said as unread, never as green
        log.warning("BEEVERFORGE_TECHLEAD_CHECKS_UNREAD %s: %s", pr, str(exc)[:200])
        return f"the checks could not be read: {str(exc)[:200]}"


def _refs(forge, pr: str):
    from beeverforge.adapters.forge.base import change_refs_of

    return change_refs_of(forge, pr=pr)


def _noted(desk: Desk, ref: str, text: str) -> str:
    """Say on the card what was done. A card that could not be told is said to the role, so that it
    does not report to a person what the card does not show."""
    from beeverforge.techlead.comments import note

    try:
        # MARKED AS THE TECH LEAD'S OWN WORDS, whichever account posted them: an unmarked comment
        # is a person's, and the platform answers a person
        desk.module()._tracker().comment(ref, note(f"**Tech Lead:** {text}"))
        return ""
    except Exception as exc:  # noqa: BLE001 — the act stands; the role must know the card is silent
        log.warning("BEEVERFORGE_TECHLEAD_CARD_NOT_TOLD card=#%s: %s", ref, str(exc)[:200])
        return " (The act was made, but the card could NOT be written on: say so in your account.)"


def _done(desk: Desk, ref: str, act: str, why: str, result: str, note: str, *,
          attempt: bool | None = None, on: str = "", **more) -> Done:
    """What every act ends with: the record the limits read, the sentence on the card, and the
    answer with its act."""
    limits.written(desk, ref, act, why, result, attempt=attempt, **more)
    silent = _noted(desk, ref, note) if note else ""
    shown = on or (f"#{ref}" if ref and ref != "-" else "")
    return Done(result + silent, (Act(act, shown, True, f"{act} on {shown}: {why[:160]}"),))


def _merged_awaiting_their_deploy(desk: Desk) -> set[str]:
    """The cards whose change is merged and whose deploy is not green yet, from the factory's own
    record of each (`lifecycle.reading`); empty when the record cannot be read."""
    from beeverforge.lifecycle import reading, record

    try:
        histories = record.cards(record.keyed_sink(), str(getattr(desk.project, "name", "") or ""))
    except Exception as exc:  # noqa: BLE001 — a floor without the mark is better than none
        log.info("could not read the record of the merged cards (%s)", str(exc)[:120])
        return set()
    return {str(card) for card, history in histories.items()
            if reading.held_by_its_deploy(history) or reading.merged_unconfirmed(history)}


def floor(desk: Desk) -> str:
    from beeverforge.runtime import lanes
    from beeverforge.runtime.waits import waits_of
    from beeverforge.techlead import sight
    from beeverforge.techlead.conversation import parked, waiting_on

    rows = product._board(desk)
    closed = {str(t.number) for t in rows if str(t.state or "") == "closed"}
    merged = _merged_awaiting_their_deploy(desk)
    out = ["# Cards open"]
    for t in (t for t in rows if str(t.state or "") != "closed"):
        try:
            waits = [w for w in waits_of(t) if str(w).lstrip("#") not in closed]
        except Exception as exc:  # noqa: BLE001 — a card whose waits cannot be read is shown without
            log.info("could not read what #%s waits for (%s)", t.number, str(exc)[:120])
            waits = []
        out.append(f"- #{t.number} [{t.column}] {t.title}"
                   + (f" (waits for {', '.join(map(str, waits))})" if waits else "")
                   + (" (MERGED: its deploy is not green yet, so the card is not delivered)"
                      if str(t.number) in merged else ""))
    out.append("\n# Jobs the factory is running or holding (a stopped one holds no place)")
    jobs = _jobs(desk)
    for j in jobs or []:
        if j.get("status") == "running":
            out.append(f"- #{j['issue']} {j.get('state')} since {j.get('start_time')}; "
                       + (waiting_on(j) or ("STOPPED" if parked(j) else "working")))
    if not jobs:
        out.append("- none" if jobs is not None else "- they could not be read: this is not `none`")
    # no lane is counted from jobs nobody could read
    lane = sight.lane_of(desk.project, jobs) if jobs is not None else None
    out.append("\n# The project's lane")
    out += (lanes.told_lines(lane) if lane is not None else
            ["It could not be read: never count the floor's slots as room for it."])
    mine = limits.rows(desk)[-12:]
    out.append("\n# What you did before (newest last)\n" + ("\n".join(
        f"- {r['at'][:16]} #{r['card']} {r['act']}: {r['why'][:200]}" for r in mine)
        or "nothing yet"))
    return "\n".join(out)


def look(desk: Desk, number: str) -> str:
    ref = _ref(desk, number)
    job = _job(desk, ref)
    card = product.read_card(desk, ref)
    pr = _pr_of(desk, ref, job)
    action = {k: v for k, v in (job.get("action") or {}).items() if v not in (None, "", [], {})}
    name = str(getattr(desk.project, "name", "") or "")
    parts = [card, "\n## The job on it, as the engine holds it\n" + (cut(json.dumps(
        {"state": job.get("state"), "status": job.get("status"), "started": job.get("start_time"),
         "ended": job.get("close_time"), "waits_on": action}, ensure_ascii=False, default=str,
        indent=1), 9000, limit="techlead.job", project=name) if job
        else "no job holds this card" + session_stops.pickup_held_note(desk.project, ref))]
    if job.get("verdict"):
        parts.append("\n## What the reviewer said\n" + cut(json.dumps(
            job["verdict"], ensure_ascii=False, default=str, indent=1), 14000,
            limit="techlead.verdict", project=name))
    if pr:
        forge = _forge(desk)
        refs = _refs(forge, pr)
        # `look` shows the head, not the diff: it is not a reading of the change (`read_change` is)
        parts.append(f"\n## Its change and the checks on it\n{pr}"
                     + (f" (branch {refs.branch}, head {refs.head[:10]})" if refs else "")
                     + "\n" + _checks_said(forge, pr))
    else:
        parts.append("\n## Its change and the checks on it\nno change was found")
    before = limits.rows(desk, ref)
    if before:
        parts.append("\n## What you already did on this card\n" + "\n".join(
            f"- {r['at']} {r['act']}: {r['why']}" for r in before)
            + f"\n(attempts today: {limits.tries_today(desk, ref)} of "
              f"{limits.allowed_tries(desk)})")
    return "\n".join(parts)


def read_log(desk: Desk, number: str) -> str:
    ref = _ref(desk, number)
    pr = _pr_of(desk, ref, _job(desk, ref))
    if not pr:
        raise Refused(f"#{ref} has no change, so no build of it failed.")
    from beeverforge.runtime.failure_evidence import scrubbed

    forge = _forge(desk)
    said = scrubbed(forge.failed_ci_logs(pr=pr) or "") or _the_deploy_that_failed(desk, ref, forge)
    # WHAT WAS ASKED AND WHAT WAS THERE, for the words that speak of a log (`techlead_words`)
    limits.written(desk, ref, "read_log", "read the log", "found" if said else "not there",
                   attempt=False, found=bool(said))
    return said or "no failed build was found on it now"


def _the_deploy_that_failed(desk: Desk, ref: str, forge) -> str:
    """What the deploy of a merged change wrote when it failed (the stage and the lines that say
    why), for a card whose checks hold no failure: "" when it did not fail, or the change is not
    merged, or the forge cannot say. A failed DEPLOY is never answered as a build that did not."""
    from beeverforge.adapters.forge.base import deploy_runs_of
    from beeverforge.runtime.failure_evidence import read_deploy_failure, scrubbed

    manifest = _manifest(desk)
    try:
        workflow, sha = _its_merge(desk, ref, forge, manifest)
    except Refused:
        return ""
    runs = deploy_runs_of(forge, workflow=workflow,
                          branch=str(getattr(manifest, "base_branch", "") or "main")) or []
    failed = next((r for r in runs if r.get("status") == "failure" and r.get("sha") == sha), None)
    if failed is None:
        return ""
    found = read_deploy_failure(forge, run=str(failed["id"])) or {}
    return scrubbed(
        f"The checks of the change were green; its DEPLOY failed (run {failed['id']}, "
        f"{failed.get('url') or found.get('url') or ''}).\n"
        + (f"The stage that failed: {found['stage']}\n" if found.get("stage") else "")
        + (f"The lines that say why:\n{found['excerpt']}" if found.get("excerpt")
           else "The forge did not give its log."))


def read_change(desk: Desk, number: str) -> str:
    ref = _ref(desk, number)
    pr = _pr_of(desk, ref, _job(desk, ref))
    if not pr:
        raise Refused(f"#{ref} has no change yet.")
    forge = _forge(desk)
    refs = _refs(forge, pr)
    diff = forge.pr_diff(pr=pr, max_chars=90000)
    if diff is None:
        raise Refused(f"The change of #{ref} could not be read just now. Try again; if it "
                      f"persists, platform_fault.")
    if refs is not None:
        limits.saw(desk, ref, refs.head)
    return (f"Head {refs.head[:10]} on {refs.branch}\n\n" if refs else "") + (
        diff or "the change is empty")


# ── acting ──────────────────────────────────────────────────────────────────────────────────────

def run_checks_again(desk: Desk, number: str, why: str) -> Done:
    from beeverforge.adapters.forge.base import RerunRefused, rerun_failed_of

    ref = _ref(desk, number)
    limits.check(desk, ref, "run_checks_again")
    pr = _pr_of(desk, ref, _job(desk, ref))
    if not pr:
        raise Refused(f"#{ref} has no change to check. Nothing was done.")
    forge = _forge(desk)
    ran = rerun_failed_of(forge, pr)
    if ran is None:
        raise Refused(f"This forge cannot run checks again from here. Nothing was done. If the "
                      f"failure is not the change's, `carry_on` once someone has re-run them on "
                      f"the forge, or `give_back` with an instruction.\n{_checks_said(forge, pr)}")
    if isinstance(ran, RerunRefused):
        raise Refused(f"The forge did not run the checks again: {ran}. Nothing was done. "
                      f"{_checks_said(forge, pr)}")
    if not list(ran):
        raise Refused(f"No blocking check of #{ref} is red and can be run again now. Nothing was "
                      f"done.\n{_checks_said(forge, pr)}")
    names = ", ".join(ran)
    left = f" Not run again (too many red): {', '.join(ran.left)}." if ran.left else ""
    return _done(desk, ref, "run_checks_again", why,
                 f"Ran again: {names}.{left} If the job is stopped it still waits for `carry_on` "
                 f"once they are green: `wait_for_checks` tells you.",
                 _say(desk, "reran", why=why))


def wait_for_checks(desk: Desk, number: str, minutes: int = 8) -> Done | str:
    from beeverforge.product import stop

    ref = _ref(desk, number)
    pr = _pr_of(desk, ref, _job(desk, ref))
    if not pr:
        raise Refused(f"#{ref} has no change to check.")
    forge = _forge(desk)
    if str(forge.pr_status(pr=pr)) == "merged":
        raise Refused(f"The change of #{ref} is merged: its checks are over, and what runs now is "
                      f"its deploy, which is watched by itself (`finish` the card to have it "
                      f"watched). Nothing was waited for.")
    from beeverforge.roles import stop_waiting

    waited = max(1, min(int(minutes), WAIT_AT_MOST))
    end = time.monotonic() + waited * 60
    while True:
        state = str(forge.pr_ci_status(pr=pr))
        if state not in ("pending",):
            return f"The checks came to an end: {state}.\n{_checks_said(forge, pr)}"
        # A TURN NEVER WAITS FOR WHAT THE PLATFORM CAN TELL IT LATER: past two minutes, or at once
        # when another stop of the project waits for the session, it gives the turn back
        other = stop_waiting.which(desk.beside, datetime.now(UTC))
        if other or time.monotonic() >= end:
            stop_waiting.awaiting(desk.beside, ref, pr, datetime.now(UTC))
            why = (f"Another stop of this project waits to be told: {other}. " if other else
                   f"It still runs after {waited} minutes. ")
            return Done(f"{why}It is still running: end your turn now, you are told when it ends."
                       f"\n{_checks_said(forge, pr)}",
                       (Act("wait_for_checks", ref, written=False, unchanged=True),))
        stop.checkpoint()
        _sleep(WAIT_EVERY)


def carry_on(desk: Desk, number: str, why: str, choice: str = "") -> Done:
    ref = _ref(desk, number)
    limits.check(desk, ref, "carry_on")
    job = _held_by(desk, ref)
    if not job:
        raise Refused(f"No job holds #{ref}, so there is nothing to carry on. If the card is in "
                      f"the backlog, `start` it; if its change is open, `give_back`.")
    if choice.strip().lower() == "merge":
        raise Refused(f"Not merged: that option forces the change of #{ref} in as it stands, past "
                      f"the rules of its base, and is a person's to pick. `take` it and `hand_in` "
                      f"to bring it up to date, `carry_on` with another of its options, or "
                      f"ask_person. Nothing was done.")
    if _at_its_merge(job) and not (job.get("action") or {}).get("working"):
        _read_before_it_goes_in(desk, ref, job)
    out = _act(desk, "resume", "If the same stop would come back, `give_back` with an "
                              "instruction, or `put_aside`.", issue=ref,
               **({"choice": choice} if choice else {}))
    return _done(desk, ref, "carry_on", why, out + _the_cause_that_stands(desk, ref, job),
                 _say(desk, "carried", why=why))


def _read_before_it_goes_in(desk: Desk, ref: str, job: dict) -> None:
    """A job at its merge, resumed, lets the change in when the rest holds: so the change that
    stands now is read first, by the Tech Lead, whole (`read_change`), as a `merge` demands."""
    pr = _pr_of(desk, ref, job)
    refs = _refs(_forge(desk), pr) if pr else None
    if refs is None:
        return
    why = limits.unread_head(desk, ref, refs.head)
    if why:
        raise Refused(f"Nothing was done: `carry_on` lets the change of #{ref} go in, and {why}. "
                      f"Read it, then carry on.")


def give_back(desk: Desk, number: str, instruction: str, why: str) -> Done:
    """The builder gets another pass with the Tech Lead's words as its brief. From a stop at the
    merge, the catalogue's `adjust` sends the same change back; from a park, the product's own
    `resume_parked` writes the instruction on the card and sends it back to work; a card no job
    holds goes back to the queue with it. A job that is RUNNING has a builder on it already: the
    pass cannot be given, and the refusal says so."""
    ref = _ref(desk, number)
    limits.check(desk, ref, "give_back")
    words = str(instruction or "").strip()
    if not words:
        raise Refused("`instruction` is empty: say what is wrong, in which file, what the builder "
                      "must do instead and the test that proves it. Nothing was done.")
    job = _job(desk, ref)
    from beeverforge.runtime import card_state
    from beeverforge.runtime.temporal.vocabulary import MERGE_WAIT

    kind = str((job.get("action") or {}).get("kind") or "")
    # THE ENGINE'S OWN WORDS (`view._domain_state`): a job at its merge is `awaiting_your_merge` or
    # `merging`, its payload `merge_wait`; with a builder already on that change the state reads
    # `repairing` and the pass cannot be given again
    builder_on_it = (job.get("state") == "repairing"
                     or bool((job.get("action") or {}).get("working")))
    at_the_merge = (job.get("state") in card_state.AT_ITS_MERGE or kind == MERGE_WAIT) \
        and not builder_on_it
    if job and job.get("status") == "running" and not at_the_merge and (
            builder_on_it or not job.get("action")):
        raise Refused(f"A builder is working on #{ref} right now: another pass cannot be given. "
                      f"`wait_for_checks` or look again when it stops. If it is not moving, "
                      f"platform_fault with what you saw.")
    if at_the_merge:
        out = _act(desk, "adjust", "If the change is not the problem, `correct_card`; if it "
                                   "cannot be mended by words, `take` it and mend it.",
                   issue=ref, instruction=words)
    else:
        out = _act(desk, "product_resume_parked", "A stop this act cannot send back from: `take` "
                   "the change and mend it, `correct_card` if the card is what is wrong, or "
                   "`put_aside`.", number=ref, instruction=words)
    return _done(desk, ref, "give_back", why, out, _say(desk, "gave_back", why=why, what=words))


def _as_the_tech_lead(desk: Desk):
    """The desk the product role's own functions are called with: the same, with one difference:
    the Tech Lead may write where a product admin may. The platform decides who the Tech Lead is
    (`roles/session`); this is where the product role's `may_agree` is answered for it."""
    class _Desk:
        def __init__(self, inner: Desk) -> None:
            self.__dict__["_inner"] = inner

        def __getattr__(self, name: str):
            return getattr(self.__dict__["_inner"], name)

        def may_agree(self) -> bool:
            return True

    return _Desk(desk)


def _no_section_in(*fields: object) -> None:
    """A field is one section's text, never a second section: a line that starts `## ` in the
    objective ends it and begins another, and a second `Acceptance criteria` there replaces what
    the card promises, past the check on the requirement. Read as the card's own parser reads
    lines (every separator it splits on)."""
    def texts(value: object):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for inner in value.values():
                yield from texts(inner)
        elif isinstance(value, (list, tuple)):
            for inner in value:
                yield from texts(inner)

    for text in (t for f in fields for t in texts(f)):
        if any(line.startswith("## ") for line in text.splitlines()):
            raise Refused("A line that starts with `## ` is a heading of the card, and no field of "
                          "it may hold one: it would open a section of its own. Say the same "
                          "without the heading, in the field it belongs to. Nothing was changed.")


def correct_card(desk: Desk, number: str, why: str, objective: str = "",
                 criteria: list | None = None, out_of_scope: list | None = None,
                 title: str = "", waits_for: list | None = None, context: str = "",
                 repository: str = "", how_to_build: list | None = None) -> Done:
    """The card's text, when the card itself is what is wrong. It never takes away a criterion that
    stands on the requirement the card cites (`limits.criteria_left_out`), unless another card of
    that requirement already carries it: it may reword what the requirement does not name, split,
    add; a promise to a client is a question for a person."""

    ref = _ref(desk, number)
    limits.check(desk, ref, "correct_card")
    _no_section_in(title, objective, criteria, out_of_scope, context, how_to_build)
    card = next((t for t in product._board(desk) if str(t.number) == ref), None)
    if card is None:
        raise Refused(f"There is no card #{ref} on this board. Nothing was changed.")
    if waits_for is not None and not (title or objective or context or criteria is not None
                                      or out_of_scope is not None or repository
                                      or how_to_build is not None):
        return _its_waits_changed(desk, ref, waits_for, why)
    job = _job(desk, ref)
    if job.get("status") == "running" and (
            not (job.get("action") or {}) or job["action"].get("working")):
        raise Refused(f"#{ref} is being worked on right now; correct it when it stops, or "
                      f"`give_back` with an instruction. Nothing was changed.")
    if criteria is not None:
        promise_kept(desk, ref, card, criteria)
    if waits_for is not None:
        _the_wait_may_be_written(desk, ref, waits_for)     # BEFORE any of the text is written
    # WRITTEN HERE AND NOT THROUGH THE PERSON'S DOOR (`roles/door.py`): nobody's word is claimed. A
    # STOPPED CARD IS CORRECTED TOO: no builder runs on it, and the resumed run reads it again.
    told, _parts, new = _corrected(desk, card, title, objective, context, criteria, out_of_scope,
                                   repository=repository, how_to_build=how_to_build)
    if waits_for is not None:
        try:
            told, new = told + "\n\n" + _its_waits_changed(desk, ref, waits_for, why).text, True
        except Refused as no:
            raise Refused(f"The text of #{ref} WAS changed; what it waits for was NOT: "
                          f"{no}") from no
    card_changes.tell_whose_went(desk.project, ref, desk.turn, now=False)
    return _done(desk, ref, "correct_card", why, told, new and _say(desk, "corrected", why=why)
                 + card_changes.before_and_now(desk.project, ref, desk.turn))


def promise_kept(desk: Desk, ref: str, card, criteria: list) -> None:
    """Refuse new criteria that drop or reword what the requirement the card cites promises, word
    for word: that is the person's to change, not the Tech Lead's. One that another card of the
    requirement already carries only moves, and may leave this one. Nothing is written here."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.product.authoring import must_be_true, norm_criterion
    from beeverforge.product.module import carried_by_the_other_cards

    cited = limits.requirement_of(getattr(card, "body", ""))
    if cited:
        context = desk.module().context()
        found = context.corpus.by_number(int(cited)) if context.available else None
        if found is None:
            raise Refused(f"#{ref} stands on REQ-{cited:04d}, which could not be read just "
                          f"now, so nothing says which criteria are its promise. Nothing was "
                          f"changed. Try again; or ask_person.")
        old = [c.text for c in parse_ticket_body(
            id="", title="", body=getattr(card, "body", ""), repo="").acceptance_criteria]
        lost = limits.criteria_left_out(
            must_be_true(getattr(found, "body", "")), old,
            [str((c or {}).get("must", "")) for c in criteria])
        if lost:    # one that another card of the requirement carries is moved, not taken away
            held = carried_by_the_other_cards(int(cited), product._board(desk), ref)
            lost = [c for c in lost if norm_criterion(c) not in held]
        if lost:
            raise Refused(
                f"Nothing was changed: the new criteria drop or reword "
                f"{'; '.join('“' + c + '”' for c in lost)}, which REQ-{cited:04d} promises "
                f"word for word. What the product promises is the person's to change, not "
                f"yours: keep those criteria as they are (reword, split or add only the "
                f"others), or ask the person with the question and the answer you would pick "
                f"(`ask_person`, or `no_card_for` with `question` in a hand-over). To move one "
                f"to the card that builds it, first write it there (`correct_card` on that "
                f"card), then take it from this one.")


def _the_wait_may_be_written(desk: Desk, ref: str, waits_for: list, why: str = ""):
    """The cards it would wait for and the reason, once the board's own check of a wait passes (a
    card that does not exist, a circle); a refusal before anything is written."""
    module = desk.module(fresh=True)
    wanted = list(dict.fromkeys(f"#{str(one).strip().lstrip('#')}" for one in waits_for or ()
                                if str(one).strip().lstrip("#")))
    reason = " ".join(str(why or "").split())[:300]
    no = module.refused_before({"kind": "waits", "number": ref, "depends_on": wanted,
                                "reason": reason})
    if no:
        raise Refused(f"What #{ref} waits for was not changed: {no} Nothing was changed.")
    return wanted, reason


def _its_waits_changed(desk: Desk, ref: str, waits_for: list, why: str) -> Done:
    """What the card waits for, written through the module's one door for it (`correct_split`),
    after the same check the product role's is given (a card that does not exist, a wait that closes
    a circle), and read back from the card. `waits_for` is every card it waits for from now on; an
    empty list is a decision to wait for nothing."""
    module = desk.module(fresh=True)
    wanted, reason = _the_wait_may_be_written(desk, ref, waits_for, why)
    result = module.correct_split(ref, actor=desk.person, depends_on=wanted,
                                  **({"because": reason} if reason else {}))
    if not result.ok:
        refusal = getattr(result, "detail", "") or "the board refused it"
        raise Refused(f"What #{ref} waits for was not changed: {refusal}. Nothing was changed.")
    held = module.waits_held(ref)
    if held is None or {str(w).lstrip("#") for w in held} != {w.lstrip("#") for w in wanted}:
        raise Refused(f"What #{ref} waits for could not be read back from the card, so it is NOT "
                      f"known to be changed: `look` at the card.")
    now = ", ".join(wanted) or "nothing"
    limits.written(desk, ref, "correct_card", why, f"waits for {now}", attempt=False, waits=True)
    return Done(f"#{ref} now waits for {now}.", (Act("correct_card", f"#{ref}", True,
                                                     f"correct_card on #{ref}: waits for {now}"),))


def _corrected(desk: Desk, card, title: str, objective: str, context: str, criteria: list | None,
               out_of_scope: list | None, asked: dict | None = None,
               repository: str = "", how_to_build: list | None = None
               ) -> tuple[str, str, bool]:
    """The card's text written over: what it reads now, what changed (`parts_told`), if any did."""
    from beeverforge.product.existing_cards import only_over_what_it_read
    from beeverforge.product.module import card_with_parts, parts_told

    repository = str(repository or "").strip()
    if not (title or objective or context or criteria is not None or out_of_scope is not None
            or repository or how_to_build is not None):
        raise Refused("Say what changes on the card. Nothing was changed.")
    product.a_title_within_the_limit(title)      # BEFORE any of the text is written
    product._each_with_its_proof(criteria)
    module, ref = desk.module(fresh=True), str(card.number)
    if repository and (no := module._not_declared_said(repository)):
        raise Refused(f"{no}. Nothing was changed.")
    if repository and (no := card_home.refused(module, ref, repository)):
        raise Refused(no)
    with only_over_what_it_read(desk, ref, asked) as card:
        old = getattr(card, "body", "") or ""
        try:
            body = card_with_parts(module, old, {k: v for k, v in (
                ("objective", objective), ("context", context), ("criteria", criteria),
                ("how_to_build", how_to_build), ("out_of_scope", out_of_scope))
                if v not in (None, "")}, card.title or "")
            if repository:
                body = card_home.given(module, ref, body, repository)
        except ValueError as exc:
            raise Refused(f"#{ref} could not be changed: {exc}. Nothing was changed.") from exc
        tracker = module._tracker()
        if body != old:
            try:
                (card_home.take if repository else card_text.write)(tracker, ref, old, body)
            except CardInWork as exc:    # its job cloned the repository it has
                raise Refused(f"{exc} Nothing was changed.") from exc
            except card_text.CardChanged as exc:
                raise Refused(f"#{ref} could not be changed: {exc}. Nothing was changed.") from exc
        named = product._keeps_its_split(card.title or "", title)
        if named:
            tracker.update_title(ref, named.strip())
    again = bool(named) and named.strip() != (card.title or "")
    parts = parts_told(old, body, title=card.title or "", retitled=again)
    return (f"#{ref} {parts} It now reads:\n\n{named or card.title}\n\n{body}", parts,
            again or body != old)


def merge(desk: Desk, number: str, why: str, checked: list) -> Done:
    """A finished change goes in. Every fact is read again inside this call, at one head commit
    which must be the one the Tech Lead read (`limits.before_merge`), and the project's own merge
    policy is asked as the factory asks it: what it leaves to a person stays theirs."""
    from beeverforge.adapters.forge.base import changed_files_of
    from beeverforge.policy import protected

    ref = _ref(desk, number)
    limits.check(desk, ref, "merge")
    job = _job(desk, ref)
    pr = _pr_of(desk, ref, job)
    if not pr:
        raise Refused(f"#{ref} has no change to merge. Nothing was done.")
    forge = _forge(desk)
    first = _refs(forge, pr)
    if first is None:
        raise Refused("Not merged: the head commit of the change could not be read, so nothing can "
                      "pin what is merged. Try again; if it persists, platform_fault.")
    checks = str(forge.pr_ci_status(pr=pr))
    mergeable = str(forge.mergeable_state(pr=pr))
    files = session_stops.read_again(lambda: changed_files_of(forge, pr=pr))
    paths = tuple(f.path for f in files) if files is not None else None
    manifest = _manifest_of_the_card(desk, ref)
    stands = _as_read(desk, ref)
    if not stands:
        raise Refused(f"Not merged: no job watches the change of #{ref}, so nothing says what the "
                      f"independent review read of it nor what holds it. `look` at the card: "
                      f"`finish` it if the change is merged, `carry_on` if its job is stopped, "
                      f"`start` it if none holds it.")
    again = _refs(forge, pr)
    read = not stands.get("unread") and stands.get("read_at") == first.head
    limits.before_merge(desk, ref, limits.Read(
        head=first.head, again=again.head if again else "", checks=checks, mergeable=mergeable,
        paths=paths, floor_unreadable=protected.floor_unreadable(manifest),
        protected=protected.violations(list(paths or ()), manifest),
        # what holds it is known of the commit that was read, and of no other
        held=session_stops.diff_now_read(
            desk.project, manifest, stands, paths,
            after_a_pass=bool(stands.get("after_a_pass")),
            diff=lambda: forge.pr_diff(pr=pr, max_chars=session_stops.WHOLE_DIFF))
        if read else None), checked)
    if not read:
        _have_it_read(desk, ref, job, first.head)
    out = _act(desk, "merge", "If the forge refuses, read why with `look`; the change may need to "
                              "be brought up to date (`take`, `hand_in`).", issue=ref, comment=why,
               head=first.head)
    done = [str(c).strip() for c in checked if str(c).strip()]
    return _done(desk, ref, "merge", why, out + f" (head {first.head[:10]})",
                 _say(desk, "merged", why=why, checked="\n".join(f"- {c}" for c in done)),
                 head=first.head)


def _have_it_read(desk: Desk, ref: str, job: dict, head: str) -> None:
    """NOTHING IS MERGED THAT NO INDEPENDENT REVIEW HAS READ AT THE COMMIT IT IS AT, whoever pushed
    it: the Tech Lead reading it is not that. So the merge is refused, and the reading is asked of
    the job, with the act a person has for it (`review`)."""
    gate = job.get("action") or {}
    unread = (f"Not merged: no independent review has read the change of #{ref} at {head[:10]}, "
              f"the commit it is at now, and your own reading of it is not one. ")
    if gate.get("working"):
        raise Refused(f"{unread}It is being worked on right now: `look` again in some minutes.")
    if gate.get("can_review") is False:
        raise Refused(f"{unread}And the job on it cannot have it read again: ask_person, who may "
                      f"merge it as it stands.")
    _act(desk, "review", f"{unread}ask_person, who may merge it as it stands.", issue=ref)
    raise Refused(f"{unread}I have asked for that reading: it takes some minutes, and what it says "
                  f"is written on the card. `look` then, and call merge again if it clears it.")


def finish(desk: Desk, number: str, why: str) -> Done:
    """A card whose change is merged and that no job holds, taken to its delivery by the act that
    exists for it (`recheck`: a later green run that contains the merge, else a watch on the merge
    commit, else — no deploy declared — the merge is the delivery). It puts nothing back to work, so
    it costs no try; the same-act limit still holds."""
    ref = _ref(desk, number)
    limits.check(desk, ref, "finish")
    if _held_by(desk, ref):
        raise Refused(f"A job holds #{ref}: it finishes its own merge, and a second look from here "
                      f"would be a second watch on one merge. Nothing was done. `look` says what "
                      f"the job is doing; `carry_on` if it is stopped.")
    out = _act(desk, "recheck", "If its change is not merged there is nothing to finish: `look` "
                                "at it, and `merge` it when it is ready. If a deploy watch "
                                "already runs, it says what it finds on the card.", issue=ref)
    return _done(desk, ref, "finish", why, out, _say(desk, "finished", why=why))


#: How long a run that was asked again may still read as failed, and how often it is looked at.
TAKEN_WITHIN = 60
TAKEN_EVERY = 5


def run_deploy_again(desk: Desk, why: str, number: str = "", pipeline: str = "") -> Done:
    """A run that failed after the merge, run again: the deploy of a card's merge commit, or a
    pipeline that is red on the main line. NEVER OVER A LATER ONE: an older run put back would
    bring an older version live, so the one that is run again is the newest that failed and holds
    the change, and nothing is while a later one runs. The card's deploy is watched again, and the
    watch says what it finds."""
    from beeverforge.adapters.forge.base import deploy_runs_of, run_again_of, runs_on_of

    if bool(str(number or "").strip()) == bool(str(pipeline or "").strip()):
        raise Refused("Give the card whose deploy failed (`number`), or the pipeline that is red "
                      "on the main line (`pipeline`), and one of them. Nothing was run.")
    forge, manifest = _forge(desk), _manifest(desk)
    branch = str(getattr(manifest, "base_branch", "") or "main")
    ref = _ref(desk, number) if number else f"main:{str(pipeline).strip()}"
    limits.check(desk, ref, "run_deploy_again")
    sha = ""
    if number:
        workflow, sha = _its_merge(desk, ref, forge, manifest)
        runs = deploy_runs_of(forge, workflow=workflow, branch=branch)
    else:
        runs = runs_on_of(forge, branch=branch, limit=60)
        runs = runs and [r for r in runs if r.get("name") == str(pipeline).strip()
                         and r.get("status") != "cancelled"]
    run = _the_run_to_repeat(forge, runs, sha)
    said = run_again_of(forge, run=str(run["id"]))
    if said is None:
        raise Refused("This forge cannot run a run again from here. Nothing was run. If nothing "
                      "but a person can start it, report_outside with the run's address.")
    if said:
        raise Refused(f"The forge did not run it again: {said}. Nothing was run.")
    follows = _it_is_watched(desk, ref, forge, run, sha) if number else (
        "You are told again if it stays red: do not wait for it.")
    return _done(desk, ref, "run_deploy_again", why,
                 f"The run {run['id']} on {str(run.get('sha') or '?')[:10]} runs again: "
                 f"{run.get('url') or ''} {follows}",
                 _say(desk, "deploy", why=why) if number else "", on=ref if not number else "")


def _its_merge(desk: Desk, ref: str, forge, manifest) -> tuple[str, str]:
    """`(the deploy the project watches, the card's merge commit)`, or why there is none to run."""
    if _held_by(desk, ref):
        raise Refused(f"A job holds #{ref}, so its change has not been delivered by a deploy yet: "
                      f"`look` at what it is doing. Nothing was run.")
    if _where(desk, ref)[0]:
        raise Refused(f"#{ref} belongs to another repository of the product, whose deploy is not "
                      f"watched from here. Nothing was run: report_outside if it has to run.")
    watch = getattr(manifest, "post_merge_deploy", None)
    if watch is None:
        raise Refused("This project declares no deploy after a merge, so there is none to run.")
    pr = _pr_of(desk, ref, {})
    sha = str((forge.merge_commit_sha(pr=pr) if pr else "") or "")
    if not sha:
        raise Refused(f"The change of #{ref} is not merged, so no deploy of it failed. Nothing was "
                      f"run. `look` at it.")
    return watch.workflow, sha


def _the_run_to_repeat(forge, runs: list[dict] | None, sha: str) -> dict:
    """The newest failed run that holds the change `sha` (any, with none given), from the runs
    newest first; a refusal where a later one runs, went green, or cannot be told apart."""
    from beeverforge.adapters.forge.base import contains_of

    if runs is None:
        raise Refused("The forge did not list its runs, so nothing says whether a later one runs. "
                      "Nothing was run. Try again; if it persists, platform_fault.")
    for run in runs:
        where = f"{run.get('id')} ({run.get('url') or ''})"
        if run.get("status") == "pending" and sha and run.get("sha") == sha:
            raise Refused(f"The deploy of this change itself is running now, since "
                          f"{run.get('at') or 'a moment ago'}: {where}. It is not a later run and "
                          f"it has not failed: `finish` the card to have it watched to its end, "
                          f"and do not run it again. Nothing was run.")
        if run.get("status") == "pending":
            from beeverforge.techlead.session_stops import later_run_holds

            raise later_run_holds(where)
        if sha and run.get("sha") != sha:
            holds = contains_of(forge, sha=sha, commit=str(run.get("sha") or ""))
            if holds is None:
                raise Refused(f"The forge could not say whether the later run {where} holds this "
                              f"change, so nothing says which to run. Nothing was run. Try again.")
            if holds is False:
                break           # older than the merge: no run of it, nor after it, is left to read
        if run.get("status") == "success":
            raise Refused(f"A later run went green with it: {where}. Nothing is left to run: "
                          f"`finish` the card." if sha else
                          f"Its newest run is green: {where}. Nothing is left to run.")
        return run
    raise Refused("No failed run was found for it among the latest ones. Nothing was run. Read "
                  "where its deploy stands; `finish` the card to have it watched.")


def _it_is_watched(desk: Desk, ref: str, forge, run: dict, sha: str) -> str:
    """The deploy of the merge commit watched again, once the forge says that it runs: a watch begun
    a second too soon reads the old failure and says it a second time."""
    if run.get("sha") != sha:
        return ("It is a later run than this change's own, which it holds: the card is delivered "
                "by itself when it goes green.")
    for _ in range(TAKEN_WITHIN // TAKEN_EVERY):
        now = next((r for r in _runs_of(desk, forge) if r.get("id") == run.get("id")), {})
        if now.get("status") != "failure":
            break
        _sleep(TAKEN_EVERY)
    out = _perform(desk, "recheck", issue=ref)
    return ("It is watched: the card is delivered when it goes green, and you are told if it fails "
            "again. Do not wait for it." if getattr(out, "ok", False) else
            f"But it is not watched ({str(getattr(out, 'message', '') or '')[:300]}): `finish` the "
            f"card later to have it read.")


def _runs_of(desk: Desk, forge) -> list[dict]:
    from beeverforge.adapters.forge.base import deploy_runs_of

    manifest = _manifest(desk)
    return deploy_runs_of(forge, workflow=manifest.post_merge_deploy.workflow,
                          branch=str(getattr(manifest, "base_branch", "") or "main")) or []


def put_aside(desk: Desk, number: str, why: str, what_is_needed: str) -> Done:
    ref = _ref(desk, number)
    limits.check(desk, ref, "put_aside")
    if not str(what_is_needed or "").strip():
        raise Refused("Say what the card needs to start again (`what_is_needed`): the person who "
                      "reads the card has nothing else to go on. Nothing was done.")
    _asked_before_a_hold_is_set_aside(desk, ref)
    out = _act(desk, "skip", "If no job holds it, there is nothing to free: the card is already "
                             "free. `ask_person` if a person must decide.", issue=ref)
    return _done(desk, ref, "put_aside", why, out, _say(
        desk, "set_aside", why=why, needed=what_is_needed))


def _asked_before_a_hold_is_set_aside(desk: Desk, ref: str) -> None:
    """A merge held for a person is set aside only once the person was asked, or the hold is gone:
    the same hold stops the next job at the same place, with nobody told."""
    job = _job(desk, ref)
    held = ((job.get("verdict") or {}).get("held_by") or {}) if job else {}
    if not (job and held.get("kind") and _at_its_merge(job)):
        return
    if any(r.get("act") == "ask_person" for r in limits.rows(desk, ref)):
        return
    raise Refused(f"Nothing was done: the merge of #{ref} is held by `{held['kind']}` and nobody "
                  f"was asked. Setting it aside leaves the same hold for the next job. "
                  f"`ask_person`, "
                  f"with the answer you would pick; or remove the hold first.")


def write_cards(desk: Desk, cards: list, requirement_number: int = 0, fault: bool = False) -> Done:
    """A card that repairs something the Tech Lead found, through the product role's own function.
    It goes to the backlog: `start` it."""
    limits.check_cards(desk, len(cards or []))
    done = product.write_cards(_as_the_tech_lead(desk), cards, requirement_number, fault)
    limits.written(desk, "-", "write_cards", f"{len(cards)} card(s)", done.text, attempt=False,
                   count=len(cards))
    return done


def _the_queue(desk: Desk) -> list[str]:
    """The open cards in the queue, in the order they start: the pickup's own. The board read says
    which cards are queued, and gives them newest first. Which column is the queue is the board's
    to say (`product/board.stages_of`): a deployment names its columns as it likes."""
    rows = [t for t in product._board(desk) if str(t.state or "") != "closed"]
    module = desk.module()
    stages = module._stages(rows)
    return module._in_the_order_they_start(
        [str(t.number) for t in rows if stages.get(t.column) == "todo"])


def _had_stopped(desk: Desk, ref: str) -> bool:
    """Whether a card is one that stopped: a job holds it parked, or the Tech Lead has acted on it
    before. A fresh card queued for the first time costs no try."""
    from beeverforge.techlead.conversation import parked

    job = _job(desk, ref)
    return bool((job and parked(job)) or limits.rows(desk, ref))


#: The acts that can remove the cause of a stop: a card queued or carried on again is not one.
_REMOVE_THE_CAUSE = frozenset({"correct_card", "take", "hand_in", "give_back", "write_cards",
                               "run_checks_again", "run_deploy_again"})


def _the_cause_that_stands(desk: Desk, ref: str, job: dict) -> str:
    """What is still true of the cause the stop recorded, in words, for an act that goes on without
    removing it (`start`, `carry_on`): the entry of the stop, and that nothing since removed it.
    "" when the job records none."""
    action = (job or {}).get("action") or {}
    entry = action.get("stop")
    if not isinstance(entry, dict) or not entry.get("code"):
        return ""
    since = str(action.get("parked_at") or "")
    removed = [r["act"] for r in limits.rows(desk, ref)
               if r.get("act") in _REMOVE_THE_CAUSE and str(r.get("at", "")) >= since[:19]]
    data = ", ".join(f"{k}={str(v)[:60]}" for k, v in (entry.get("data") or {}).items())
    return (f" The cause on record is `{entry['code']}`"
            + (f" ({entry.get('what')})" if entry.get("what") else "")
            + (f", {data}" if data else "") + ". "
            + (f"Since it stopped you made: {', '.join(removed)}; `look` whether that removed it."
               if removed else "Since it stopped you made no act that removes it, so it is still "
               "true, and the card will stop again for it: remove the cause first (`correct_card`, "
               "`take`, `give_back`), or `ask_person`, or `put_aside`."))


def start(desk: Desk, cards: list, why: str, first: bool = False) -> Done:
    if not [c for c in cards or [] if str(c).strip()]:
        raise Refused("No card was given. Nothing was queued.")
    rows = product._board(desk)
    refs = [_ref(desk, c, rows) for c in cards]
    stopped = {ref: _had_stopped(desk, ref) for ref in refs}
    for ref in refs:
        if stopped[ref]:
            limits.check(desk, ref, "start")
    lines, acts = [], []
    for ref in refs:
        try:
            said_by = _act(desk, "product_ask_queue", "Read why with `look`; if the card needs "
                           "refinement, `correct_card` or `ask_person`.", card=ref)
        except Refused as no:
            if not lines:
                raise
            # THE EARLIER CARDS ARE IN THE QUEUE, so this is an answer and not a refusal: "nothing
            # was changed" would be false, and the acts already made must stay in the turn's record
            why_not = str(no).replace(" Nothing was changed.", "")
            lines.append(f"#{ref} was NOT queued, and the cards after it were not tried: {why_not}")
            acts.append(Act("start", f"#{ref}", False, f"#{ref} was not queued: {why_not[:160]}"))
            return Done("Only some of the cards were queued.\n" + "\n".join(lines), tuple(acts))
        if first:
            # before the first card that is not of this call: the ones given keep the order given
            ahead = [n for n in _the_queue(desk) if n not in refs]
            if ahead:
                try:
                    said_by += " " + _act(desk, "product_ask_reorder", "", card=ref,
                                          before=ahead[0])
                except Refused as no:
                    said_by += (" (it was queued but not moved first: "
                                f"{str(no).replace(' Nothing was changed.', '')})")
        said_by += (_the_cause_that_stands(desk, ref, _job(desk, ref)) if stopped[ref]
                    else session_stops.pickup_held_note(desk.project, ref))
        done = _done(desk, ref, "start", why, said_by, _say(desk, "started", why=why),
                     attempt=stopped[ref])
        lines.append(done.text)
        acts += list(done.acts)
    return Done("\n".join(lines), tuple(acts))


def _put_to_a_person(desk: Desk, ref: str, words: str, *, at_its_merge: bool = False):
    """The question through the platform's own way for one (`runtime/temporal/asks.ask_first`): the
    product owner answers it from the record when the record does, and what it cannot is put to the
    card's requester, on the card and in the list of what waits for them. A card that names nobody
    asks the product's admins."""
    from beeverforge.runtime.temporal import asks

    tracker = desk.module()._tracker()
    ticket = tracker.get_ticket(ref)

    def put(to: tuple[str, ...] = ()):
        return asks.ask_first(
            desk.project, tracker, ticket, [words],
            trigger=asks.AT_THE_MERGE if at_its_merge else "techlead", now=desk._stamp,
            lang=str(getattr(desk.project, "language", "") or ""), park=False, group="gate",
            asked_of=to)

    asked = put()
    if asked.outcome == asks.NOBODY:
        admins = getattr(getattr(desk.project, "product", None), "admins", None) or ()
        if who := tuple(str(a) for a in admins if str(a).strip()):
            asked = put(who)
    return asked


def _at_its_merge(job: dict) -> bool:
    """Whether the job waits at its merge (`view._domain_state`'s own words for it)."""
    from beeverforge.runtime import card_state
    from beeverforge.runtime.temporal.vocabulary import MERGE_WAIT

    return (job.get("state") in card_state.AT_ITS_MERGE
            or (job.get("action") or {}).get("kind") == MERGE_WAIT)


def _beside_the_gate(desk: Desk, ref: str, words: str) -> bool:
    """Whether the question now stands beside the merge a person decides (`view.ask_at_the_gate`).
    One that could not be put there is on the card, and that is said."""
    try:
        _the_job(desk, ref, "ask_at_the_gate", question=words)
        return True
    except Exception as exc:  # noqa: BLE001 — the card and the conversation carry it
        log.warning("BEEVERFORGE_TECHLEAD_GATE_NOT_TOLD card=#%s: %s", ref, str(exc)[:200])
        return False


def ask_person(desk: Desk, number: str, question: str, you_would_pick: str,
               what_you_found: str = "") -> Done:
    """Only for what is theirs to decide. In business words, with the answer the Tech Lead would
    pick: which words is the instruction's job; an empty answer is a refusal. THE CARD IS
    SET ASIDE FIRST: an answer may take days, and it is the card that they answer, not a job.

    AT A PERSON'S MERGE NOTHING MOVES: they are at that gate already, and the
    question and what was found are added to what they read there. The gate is theirs to answer."""
    from beeverforge.runtime.temporal import asks
    from beeverforge.techlead.conversation import parked

    ref = _ref(desk, number)
    if not str(question or "").strip():
        raise Refused("`question` is empty. Nothing was asked.")
    if not str(you_would_pick or "").strip():
        raise Refused("`you_would_pick` is empty: a question with no answer to confirm sends a "
                      "person to work out what you need. Say what you would pick and why, then "
                      "ask again. Nothing was asked.")
    freed = ""
    job = _job(desk, ref)
    session_stops.refuse_its_own_retry((job or {}).get("action") or {}, ref, "asked")
    at_its_merge = _at_its_merge(job)
    if job and parked(job) and not at_its_merge:
        freed = " " + _act(desk, "skip", "The question was not asked: the card is set aside "
                                         "first, and it was not. Look at it again.", issue=ref,
                           quiet=True)
    found = str(what_you_found or "").strip()
    words = _say(desk, "asked_with" if found else "asked", question=question, found=found,
                 pick=you_would_pick.strip().rstrip(".") if found else you_would_pick)
    asked = _put_to_a_person(desk, ref, words,
                             **({"at_its_merge": True} if at_its_merge else {}))
    beside = (at_its_merge and asked.outcome != asks.ANSWERED
              and _beside_the_gate(desk, ref, words))
    if asked.outcome == asks.ANSWERED:
        said_by = ("The product's own record answers it, and what it says is now on the card: "
                   "`look` at it, and go on from there. Nobody was asked.")
    elif at_its_merge and (beside or asked.outcome == asks.ASKED):
        said_by = ("The person who decides this merge was asked"
                   + (", on the card and in the list of what waits for them"
                      if asked.outcome == asks.ASKED else "")
                   + (", and it stands beside the merge" if beside else "")
                   + ". Nothing was merged and nothing moved: the card waits at its merge until "
                     "they answer, and holds up no other card while it does.")
    elif asked.outcome == asks.ASKED:
        said_by = ("The person who decides was asked, on the card and in the list of what waits "
                   "for them. It goes on when they say so; their answer comes to you.")
    else:
        why = asked.degraded or asked.note or asked.outcome
        if freed:
            # IT WAS SET ASIDE and the record must say so: a later look reads what was done
            limits.written(desk, ref, "put_aside", "it was set aside for a question that "
                           "reached nobody", freed.strip(), attempt=False)
        raise Refused(f"The question reached nobody ({why}).{freed} platform_fault with this, so "
                      f"that somebody reads it.")
    return _done(desk, ref, "ask_person", question,
                 said_by + freed, "")


def _what_it_was_told_of(desk: Desk) -> str:
    """The key of the stop this turn is about (`techlead_session.wake` names the turn by it)."""
    return str(desk.turn or "").rpartition("#")[0]


def report_outside(desk: Desk, what: str, evidence: str, what_must_be_done: str,
                   number: str = "") -> Done:
    """The cause is neither the change nor the factory (a disk that is full, a service that is down,
    an access that ended), and somebody who runs it has to act. THEY ARE TOLD NOW, with the
    evidence, by the road the stop always had; from here it is theirs."""
    from beeverforge.ops import notice
    from beeverforge.roles import handed_over

    if not (str(what).strip() and str(evidence).strip() and str(what_must_be_done).strip()):
        raise Refused("Say what the cause is (`what`), show it (`evidence`: the line of the log, "
                      "the run, the address) and what somebody has to do (`what_must_be_done`). "
                      "Nobody was told.")
    ref = _ref(desk, number, may_be_none=True)
    words = _say(desk, "outside", what=what.strip(), evidence=evidence.strip(),
                 needed=what_must_be_done.strip())
    gate, told = (_job(desk, ref).get("action") or {}) if ref else {}, _what_it_was_told_of(desk)
    session_stops.refuse_its_own_retry(gate, ref, "reported")
    stop = session_stops.stop_key_wake(ref, gate, told, what)
    if stop is not None:
        where = handed_over.to_people(desk.project, stop, words)
        if not where:
            raise Refused("Nobody could be told just now, and nothing was changed. Try again in a "
                          "moment.")
    else:
        sent = notice.notify(desk.project, seen=words, card=ref, by=notice.SESSION_LEAD,
                             kind=notice.OUTSIDE, matter=what, whole=True)
        where = f"the people who run the factory (notice {sent.id})"
    return _done(desk, ref or "-", "report_outside", what,
                 f"Told to {where}, with the evidence. It is theirs from here: go on with the "
                 f"rest.",
                 "", on=f"#{ref}" if ref else "")


def answer_notice(desk: Desk, notice_id: str, what_you_did: str, evidence: str) -> Done:
    """A notice is settled by what was done, never by having been read."""
    from beeverforge.ops import notice

    if not (str(what_you_did).strip() and str(evidence).strip()):
        raise Refused("Say what you did about it (`what_you_did`) and where that shows "
                      "(`evidence`). A notice is not settled by having been read. Nothing was "
                      "answered.")
    return _the_notice(desk, "answer_notice", notice_id, what_you_did, lambda: notice.settled(
        desk.project, notice_id, done=f"{what_you_did.strip()} ({evidence.strip()})"),
        "It is settled, and whoever raised it is told what you did.")


def pass_on_notice(desk: Desk, notice_id: str, why: str, what_they_must_do: str) -> Done:
    from beeverforge.ops import notice

    if not (str(why).strip() and str(what_they_must_do).strip()):
        raise Refused("Say what you found and tried (`why`) and what somebody has to do "
                      "(`what_they_must_do`). Nothing was passed on.")
    return _the_notice(desk, "pass_on_notice", notice_id, why, lambda: notice.to_people(
        desk.project, notice_id, tried=f"{why.strip()}\n{what_they_must_do.strip()}"),
        _whose_now)


def _whose_now(one: dict) -> str:
    """Who a notice the session passed on is with, as `notice.to_people` gave it."""
    from beeverforge.ops import notice

    if str(one.get("by")) != notice.FACTORY or not one.get("first"):
        return ("The people who run the factory are told, with what you found and tried. It is "
                "theirs from here.")
    if one.get("with"):
        return (f"The people who run the factory have it, by your notice {one['with']}, and nobody "
                f"else is asked. You are told when they answer.")
    if one.get("card"):
        return ("The product owner and whoever asked for the card are asked, with what you found. "
                "It is theirs from here.")
    return ("Whoever asked for the work is told that it did not finish: their word starts it "
            "again. The people who run the factory are not told.")


def _the_notice(desk: Desk, act: str, notice_id: str, why: str, do, said_by) -> Done:
    """`said_by`: what the role is told, or what says it from the notice itself."""
    try:
        there = do()
    except Exception as exc:  # noqa: BLE001 — said to the role: nothing was recorded
        log.warning("BEEVERFORGE_TECHLEAD_NOTICE_NOT_ANSWERED %s (%s)", notice_id, str(exc)[:200])
        raise Refused(f"The notice {notice_id} could not be answered just now "
                      f"({str(exc)[:200]}). Nothing was changed. Try again; if it persists, "
                      f"platform_fault.") from exc
    if there is None:
        raise Refused(f"No open notice of yours is called {str(notice_id)[:40]}: it was answered "
                      f"or taken back, or is not technical. Nothing was changed.")
    said = said_by(there) if callable(said_by) else said_by
    return _done(desk, str(there.get("card") or "-"), act, why, f"{there['id']}: {said}", "",
                 attempt=False, on=there["id"])


def platform_fault(desk: Desk, what: str, evidence: str, way_around: str, number: str = "") -> Done:
    """The factory itself misbehaved: for the people who run it, never for the people who use it."""
    from beeverforge.ops import notice

    if not (str(what).strip() and str(evidence).strip()):
        raise Refused("Say what failed (`what`) and show it (`evidence`: the output, the ids, the "
                      "times). A report with no evidence cannot be acted on. Nothing was sent.")
    try:
        ref = _ref(desk, number, may_be_none=True)
    except Refused:     # a report is never held back by a card the board does not know
        ref, what = "", f"{what} (the card it names: {str(number)[:40]})"
    sent = notice.notify(
        desk.project, seen=f"{what}\n\nEvidence: {evidence}\n\nHow it was gone around: "
                           f"{way_around}", card=ref, by=notice.SESSION_LEAD, kind="defect",
        matter=what, whole=True)
    return _done(desk, ref or "-", "platform_fault", what, "Reported to the people who run the "
                 f"factory (notice {sent.id}). It does not move the card: that is still yours.",
                 "", on=f"#{ref}" if ref else "")


# ── the bench ───────────────────────────────────────────────────────────────────────────────────

#: How long one git command may take.
GIT_SECONDS = 600

#: What every git call here runs with: no hook, no monitor, no link of the repository's followed,
#: and an author of its own.
_SAFE = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c",
         "core.symlinks=false", "-c", "submodule.recurse=false", "-c", "commit.gpgsign=false",
         "-c", "user.name=Tech Lead", "-c", "user.email=techlead@factory.invalid")


def _git(work: Work, *args: str, secret: str = "") -> tuple[int, str]:
    """One git command on the platform's own repository of a change, over the bench's files; its
    words with the secret taken out of them."""
    from beeverforge import gitcredential

    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_DIR": str(work.kept),
           "GIT_WORK_TREE": str(work.bench)}
    command, env = gitcredential.signed(["git", *_SAFE, *args], env)
    try:
        run = subprocess.run(command, capture_output=True, text=True, timeout=GIT_SECONDS,
                             cwd=work.bench, env=env)
        code, text = run.returncode, run.stdout + run.stderr
    except subprocess.TimeoutExpired:
        # SAID WITHOUT THE COMMAND: the exception quotes it whole, and a fetch or a push carries
        # the repository's address in it
        code, text = 124, f"git did not end within {GIT_SECONDS} seconds"
    for hide in filter(None, {secret, *re.findall(r"//[^/@\s]+@", secret)}):
        text = text.replace(hide, "<the repository>")
    return code, cut(text, 4000, end=True) if code else text


@dataclass(frozen=True)
class Work:
    """One change being mended: the files the session edits, and the platform's own repository of
    it, which is nowhere the session may write."""

    bench: Path
    kept: Path

    def meta(self) -> dict:
        try:
            return json.loads((self.kept / "taken.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}


def _work(desk: Desk, ref: str) -> Work:
    """BESIDE THE SHELF, NOT UNDER THE BENCH, and filed by the conversation: two projects of one
    product have cards of the same number."""
    return Work(bench=desk.beside / "bench" / ref,
                kept=desk.shelf / "techlead-changes" / desk.beside.name / ref)


def _index(work: Work) -> dict[str, str]:
    """`path -> blob` of the index, for the entries that are settled (stage 0)."""
    # NUL-SEPARATED: a file name may hold any separator a text reader splits on (U+2028, a form
    # feed), and one such name made the whole change impossible to take
    _, out = _git(work, "-c", "core.quotePath=false", "ls-files", "-s", "-z")
    found = {}
    for line in out.split("\0"):
        if not line:
            continue
        head, _, path = line.partition("\t")
        _mode, blob, stage = head.split()[:3]
        if stage == "0":
            found[path] = blob
    return found


def take(desk: Desk, number: str) -> Done:
    """The card's change in a folder of its own, with the main line merged in and not committed:
    where both changed the same lines both sides are marked."""
    ref = _ref(desk, number)
    limits.check(desk, ref, "take")
    pr = _pr_of(desk, ref, _job(desk, ref))
    if not pr:
        raise Refused(f"#{ref} has no change to take. Nothing was done.")
    if _where(desk, ref)[0]:
        raise Refused(f"#{ref} belongs to another repository of the product, and the bench is of "
                      f"the project's own: it cannot be taken here, and nothing was pushed to the "
                      f"wrong one. `give_back` with an instruction, or `ask_person`. Nothing was "
                      f"done.")
    forge = _forge(desk)
    refs = _refs(forge, pr)
    if refs is None:
        raise Refused("The branch of the change could not be read, so it cannot be taken. Try "
                      "again; if it persists, platform_fault.")
    if not _is_its_own(desk, ref, refs.branch):
        raise Refused(f"The change found for #{ref} is on the branch `{refs.branch}`, which is not "
                      f"this card's own: it was not made by the factory for it. Nothing was done.")
    url = forge.push_remote()
    if not url:
        raise Refused("This forge has no address to fetch the change from. platform_fault.")
    work = _work(desk, ref)
    _sweep(desk, ref)
    for gone in (work.kept, work.bench):
        shutil.rmtree(gone, ignore_errors=True)
    for made in (work.kept, work.bench):
        made.mkdir(parents=True)
    _git(work, "init", "-q")
    fetches = (f"+refs/heads/{refs.base}:refs/heads/base",
               f"+refs/heads/{refs.branch}:refs/heads/change")
    # SHALLOW FIRST: a change is a few commits on a base that moved a little, and the whole history
    # of the repository, per card, was kept for nothing. Deepened only when the two do not meet.
    code, text = _git(work, *gitpin.pinned(
        ["fetch", "-q", "--no-write-fetch-head", f"--depth={FETCH_DEPTH}", "--", url, *fetches]),
                      secret=url)
    if not code and _git(work, "merge-base", "refs/heads/base", "refs/heads/change")[0]:
        code, text = _git(work, *gitpin.pinned(
            ["fetch", "-q", "--no-write-fetch-head", "--unshallow", "--", url, *fetches]),
                          secret=url)
    (work.kept / "FETCH_HEAD").unlink(missing_ok=True)
    if code:
        raise Refused(f"The change could not be fetched: {text}. Nothing was done.")
    _, taken = _git(work, "rev-parse", "refs/heads/change")
    code, text = _git(work, "checkout", "-q", "-f", "-B", "work", "refs/heads/change")
    if code:
        raise Refused(f"The bench could not be made: {text}. Nothing was done.")
    _git(work, "merge", "--no-commit", "--no-ff", "refs/heads/base")
    _, both = _git(work, "-c", "core.quotePath=false", "diff", "--name-only", "-z",
                   "--diff-filter=U")
    _, status = _git(work, "status", "--short")
    conflicts = [x for x in both.split("\0") if x]
    (work.kept / "taken.json").write_text(json.dumps({
        "pr": pr, "branch": refs.branch, "base": refs.base, "head": taken.strip(),
        "index": _index(work), "conflicts": conflicts}), encoding="utf-8")
    limits.saw(desk, ref, taken.strip())
    where = f"bench/{ref}/"
    text = (f"The change of #{ref} (branch {refs.branch}, head {taken.strip()[:10]}) is in "
            f"`{work.bench}`, with the main line ({refs.base}) merged into it and not committed.\n"
            + ("Both sides changed the same lines in:\n"
               + "\n".join(f"- {where}{x}" for x in conflicts)
               + "\nEach place is marked <<<<<<< / ======= / >>>>>>>. Edit each so that what the "
                 "main line has stays and what the card adds stays, and no marker is left.\n"
               if conflicts else "Nothing conflicts.\n")
            + f"Then `hand_in`. Do not change a test to make a check pass: a test you change is "
              f"written on the card and the change is not merged by you.\n\nWhat differs now:\n"
              f"{cut(status, 8000)}")
    return _done(desk, ref, "take", "to mend the change by hand", text, "", attempt=False)


def _text_of(work: Work, what: str) -> str | None:
    code, text = _git(work, *(("cat-file", "-p", what) if ":" not in what else ("show", what)))
    return text if code == 0 else None


def _before_of(work: Work, meta: dict, path: str) -> str | None:
    """A file as the change had it when it was taken (`None`: it did not exist)."""
    blob = (meta.get("index") or {}).get(path)
    return (_text_of(work, blob) if blob and path not in meta.get("conflicts", []) else
            _text_of(work, f"refs/heads/change:{path}"))


def _assertions_note(work: Work, meta: dict, path: str, now: dict) -> str:
    """What one test file asserted before and after the Tech Lead's hand."""
    return limits.what_a_test_asserted(
        path, _before_of(work, meta, path), _text_of(work, now[path]) if path in now else None)


def _loosened_by_hand(work: Work, meta: dict, changed: list[str], now: dict) -> list[str]:
    """What the Tech Lead's edits loosen of the project's own checks: the platform's reading of a
    builder's change (`policy.loosened`), over a diff of exactly the files it touched. A test
    switched off by a line of configuration is not a test file, and is read here all the same."""
    import difflib

    from beeverforge.policy import loosened

    def lines(text: str | None) -> list[str]:
        # one line per "\n": the reader of a diff splits on every separator Python knows, and a
        # form feed inside a line must not become two
        return [re.sub(r"[\r\x0b\x0c\x1c-\x1e\x85\u2028\u2029]", " ", x) + "\n"
                for x in (text or "").split("\n")]

    parts = []
    for path in changed:
        before = _before_of(work, meta, path)
        after = _text_of(work, now[path]) if path in now else None
        parts.append("".join(difflib.unified_diff(
            lines(before), lines(after),
            "a/" + path if before is not None else "/dev/null",
            "b/" + path if after is not None else "/dev/null", n=0)).replace(
                "--- ", f"diff --git a/{path} b/{path}\n--- ", 1))
    return loosened.said("".join(parts))


def _only_a_persons(desk: Desk, paths: list[str]) -> list[str] | None:
    """Which of `paths` only a person lets in: a pipeline definition, the project's own file for the
    factory or a policy file. None when the list of protected paths could not be read."""
    from beeverforge.policy import protected

    manifest = _manifest(desk)
    if protected.floor_unreadable(manifest):
        return None
    return sorted(set(protected.violations(list(paths), manifest))
                  | {p for p in paths if limits.is_a_pipeline(p)})


def _refuse_what_only_a_person_may_change(desk: Desk, ref: str, changed: list[str],
                                          tests: list[str]) -> None:
    """A pipeline, the manifest or a policy file is never pushed by the Tech Lead's hand: the
    project's pipeline runs the pushed definition on the branch with the project's secrets, before
    anybody reads it, and a merge already armed on the change never reads the new head again. The
    same rule as the merge's (`policy.protected`), applied BEFORE the push, where it can still stop
    it; and a change a merge is armed on takes no edit to a test either."""
    hits = _only_a_persons(desk, changed)
    if hits is None:
        raise Refused("Not handed in: this installation could not read its own list of protected "
                      "paths, so nothing says what may be pushed. Nothing was pushed. "
                      "platform_fault with that, and ask_person.")
    if hits:
        raise Refused(
            f"Not handed in: the bench changes {', '.join(hits[:8])}: a pipeline definition, the "
            f"project's own file for the factory (`.beeverforge/project.yaml`; a package or "
            f"requirements file is not one) or a policy file, which only a person lets in. "
            f"Nothing was pushed. Undo that edit on the bench and call again; if the change "
            f"needs it, ask_person with what it would do to the file.")
    job = _job(desk, ref)
    armed = job.get("state") == "merging" or bool((job.get("action") or {}).get("auto"))
    if tests and armed:
        raise Refused(
            f"Not handed in: this change is set to merge by itself as soon as its checks are "
            f"green, and the bench changes {', '.join(tests[:6])}: a test edited by the same hand "
            f"would go in unread. Nothing was pushed. ask_person, or put_aside; or undo the edit "
            f"to the test.")


#: The depth of the first fetch of a change and of its base (`take`).
FETCH_DEPTH = 50

#: How long a bench nobody handed in is kept: a change that was taken and left for two days is not
#: being mended.
BENCH_KEPT_DAYS = 2


def _put_away(work: Work) -> None:
    """THE BENCH AND THE PLATFORM'S COPY GO once the change is pushed: each is a whole checkout and
    the repository's history, per card, under the product's state, which the daily backup
    archives, and nothing read them again. A second mend `take`s the change from where it stands
    now (and is counted for the day, as the first was)."""
    for gone in (work.bench, work.kept):
        shutil.rmtree(gone, ignore_errors=True)


def _sweep(desk: Desk, keep: str) -> None:
    """What was taken and never handed in, past `BENCH_KEPT_DAYS`: the other cards' benches and
    copies are removed, whatever became of their cards."""
    cutoff = time.time() - BENCH_KEPT_DAYS * 86400
    for root in (desk.beside / "bench", desk.shelf / "techlead-changes" / desk.beside.name):
        for old in root.glob("*") if root.is_dir() else ():
            try:
                if old.name != keep and old.stat().st_mtime < cutoff:
                    shutil.rmtree(old, ignore_errors=True)
            except OSError as exc:
                log.info("BEEVERFORGE_TECHLEAD_BENCH_NOT_SWEPT %s: %s", old, str(exc)[:120])


def hand_in(desk: Desk, number: str, what_you_did: str) -> Done:
    """What is on the bench goes to the change: committed, and pushed by the platform to the
    change's own branch with a lease on the head that was taken."""
    ref = _ref(desk, number)
    limits.check(desk, ref, "hand_in")
    work = _work(desk, ref)
    meta = work.meta()
    if not meta or not work.bench.is_dir():
        raise Refused(f"#{ref} is not on your bench: `take` it first. Nothing was done.")
    if inner := next((p for p in work.bench.rglob(".git")), None):
        raise Refused(f"Not handed in: `{inner.relative_to(work.bench)}` is a repository inside "
                      f"the bench, and the bench holds files only. `take` the change again and "
                      f"make only the edits. Nothing was pushed.")
    _git(work, "add", "-A")
    code, marks = _git(work, "grep", "--cached", "-n", "-I", "-E", "^(<<<<<<<|>>>>>>>) ")
    if code > 1:     # 1 is "no match"; anything else is a search that did not run
        raise Refused(f"The bench could not be searched for conflict markers: {marks}. Nothing "
                      f"was pushed.")
    if code == 0 and marks.strip():
        raise Refused(f"Not handed in: conflict markers are still there:\n{cut(marks, 4000)}\nEdit "
                      f"them out and call again. Nothing was pushed.")
    now = _index(work)
    was = meta.get("index") or {}
    changed = sorted({p for p, b in now.items() if was.get(p) != b}
                     | {p for p in was if p not in now} | set(meta.get("conflicts") or ()))
    tests = [p for p in changed if limits.is_a_test(p)]
    _refuse_what_only_a_person_may_change(desk, ref, changed, tests)
    forge = _forge(desk)
    if str(forge.pr_status(pr=meta["pr"])) != "open":
        raise Refused(f"The change of #{ref} is not open any more, so nothing is pushed to it. "
                      f"Look at the card: it may have been merged or closed.")
    # THE JOB THAT HOLDS THE CARD IS TOLD FIRST, as it is before every other pass: from there it
    # merges nothing by itself, and once the push is made it has the new head read by the reviewer.
    # One that does not answer may be merging, so nothing is pushed under it
    hand = {"told": _the_job_is_told(desk, ref, meta["head"]), "tried": False}
    try:
        return _commit_and_push(desk, ref, work, meta, what_you_did, changed=changed, tests=tests,
                                now=now, forge=forge, hand=hand)
    finally:
        if hand["told"]:
            _the_hand_off(desk, ref, meta["head"], hand["tried"])


def _the_job_is_told(desk: Desk, ref: str, was: str) -> bool:
    """Whether a job holds the card and says that the change may be pushed to; False: none holds it,
    and the next one finds the change open and has it read. A refusal when nobody can say."""
    try:
        return _a_hand_on(desk, ref, was)
    except Exception as exc:  # noqa: BLE001 — said to the role: a push nobody was told of is not made
        log.warning("BEEVERFORGE_TECHLEAD_JOB_NOT_TOLD card=#%s: %s", ref, str(exc)[:200])
        raise Refused(f"Not handed in: the job that holds #{ref} could not be told of the push "
                      f"({str(exc)[:200]}), and it would go on with what it knew before. Nothing "
                      f"was pushed, and your bench is as you left it. `look` at what it is doing "
                      f"and call again; if it never answers, platform_fault.") from exc


def _commit_and_push(desk: Desk, ref: str, work: Work, meta: dict, what_you_did: str, *,
                     changed: list[str], tests: list[str], now: dict, forge, hand: dict) -> Done:
    """The push itself, once the job that holds the card has stopped for it."""
    # NOTHING IS PUSHED INTO A PULL REQUEST ON WHICH A MERGE IS ARMED, WHOEVER ARMED IT, the
    # platform included: the forge would complete the merge with what the hand wrote in it, read by
    # nobody. Asked after the job has stopped, and before anything is committed or pushed.
    from beeverforge.adapters.forge.base import arming_of

    armed = arming_of(forge, meta["pr"])
    if armed is None:
        raise Refused(f"Not handed in: the forge did not say whether a merge is armed on the "
                      f"change of #{ref}, and nothing is pushed into one that may be. Nothing was "
                      f"pushed. Try again; if it persists, ask_person.")
    if armed.armed:
        who = ("the platform" if armed.ours else
               armed.by or "an account that is not this platform")
        raise Refused(f"Not handed in: {who} set the change of #{ref} to merge by itself once "
                      f"its checks pass, and nothing is pushed into a merge that is armed: it "
                      f"would go in with nobody having read it. Nothing was pushed. ask_person: "
                      f"they withdraw that merge, or merge the change themselves.")
    refs = _refs(forge, meta["pr"])
    if refs is None or refs.branch != meta["branch"] or not _is_its_own(desk, ref, refs.branch):
        raise Refused("The branch of the change could not be confirmed as the card's own, so "
                      "nothing was pushed. Try again; if it persists, platform_fault.")
    if refs.head != meta["head"]:
        raise Refused(f"The change moved since you took it (you took {meta['head'][:10]}, it is at "
                      f"{refs.head[:10]} now), and nothing was pushed. `take` it again: what you "
                      f"mended needs to be done on the new head.")
    notes = [_assertions_note(work, meta, p, now) for p in tests]
    loosens = _loosened_by_hand(work, meta, changed, now)
    code, out = _git(work, "commit", "-q", "-m",
                     f"Bring #{ref} up to date with {meta['base']}\n\n{what_you_did.strip()}")
    _, head = _git(work, "rev-parse", "HEAD")
    head = head.strip()
    if head == meta["head"]:
        raise Refused(f"Not handed in: there is nothing to commit, the bench is the change as you "
                      f"took it ({cut(out.strip(), 1000) or 'no difference'}). Nothing was pushed.")
    url = forge.push_remote()
    if not url:
        raise Refused("This forge has no address to push to. platform_fault. Nothing was pushed.")
    hand["tried"] = True        # from here it may have been pushed, whatever git answers
    code, out = _git(work, *gitpin.pinned(
        ["push", "-q", f"--force-with-lease=refs/heads/{meta['branch']}:{meta['head']}", "--", url,
         f"HEAD:refs/heads/{meta['branch']}"]), secret=url)
    if code:
        raise Refused(f"It could not be pushed: {out}. Nothing was pushed.")
    _put_away(work)
    note = _say(desk, "handed_in", why=what_you_did) + (
        "\n\n" + _say(desk, "tests", tests="\n".join(f"- {n}" for n in notes)) if notes else ""
    ) + ("\n\n" + _say(desk, "loosens", what="\n".join(f"- {x}" for x in loosens))
         if loosens else "")
    return _done(desk, ref, "hand_in", what_you_did,
                 f"Pushed to {meta['branch']} ({head[:10]}), {len(changed)} file(s) changed by "
                 f"you ({len(tests)} of them tests). The project's pipeline is testing it now: "
                 f"`wait_for_checks`. "
                 + ("The job on the card was told, and has the reviewer read it. When the checks "
                    "are green: `carry_on` if the job is stopped; at its merge, `look` at what "
                    "the reviewer said." if hand["told"] else
                    "When they are green, `start` the card: its next job has the reviewer read "
                    "what you pushed."), note, files=changed, tests=tests,
                 loosens=loosens, head=head)


def _on_the_bench(desk: Desk, number: str) -> tuple[str, Work]:
    ref = _ref(desk, number)
    work = _work(desk, ref)
    if not work.meta() or not work.bench.is_dir():
        raise Refused(f"#{ref} is not on your bench: `take` it first. Nothing was done.")
    return ref, work


def _inside_the_bench(work: Work, ref: str, path: str) -> str:
    """`path` as it is called from the root of the card's bench. Taken as the session may spell it:
    whole, as `take` lists it (`bench/<card>/…`) or from the bench's root. No link is followed and
    git's own names are never touched."""
    typed = str(path or "")
    if not typed.strip() or "\0" in typed:
        raise Refused("No path was given. Nothing was done.")
    outside = Refused(f"`{typed}` is not inside the bench of #{ref}. Nothing was done.")
    asked = PurePosixPath(typed)
    if asked.is_absolute():
        if not asked.is_relative_to(work.bench):
            raise outside
        parts = asked.relative_to(work.bench).parts
    else:
        parts = asked.parts[2:] if asked.parts[:2] == ("bench", ref) else asked.parts
    walked: list[str] = []
    for part in parts:
        if part == "..":
            if not walked:
                raise outside
            walked.pop()
            continue
        if part.lower() == ".git":
            raise Refused(f"`{typed}` is git's own, and the bench holds files only. Nothing was "
                          f"done.")
        walked.append(part)
        if os.path.islink(os.path.join(work.bench, *walked)):
            raise Refused(f"`{typed}` goes through a symbolic link. Nothing was done.")
    real = os.path.realpath(os.path.join(work.bench, *walked))
    if not walked or not real.startswith(os.path.realpath(work.bench) + os.sep):
        raise outside
    return "/".join(walked)


def _a_file_on_the_bench(work: Work, ref: str, path: str) -> str:
    rel = _inside_the_bench(work, ref, path)
    if not os.path.isfile(work.bench / rel):
        raise Refused(f"`{rel}` is not a file on the bench of #{ref}. Nothing was done.")
    return rel


def _not_only_a_persons(desk: Desk, paths: list[str]) -> None:
    """Asked before the bench is touched: `hand_in` refuses these, and a file taken away or moved
    cannot be put back with the session's own edits."""
    hits = _only_a_persons(desk, paths)
    if hits is None:
        raise Refused("This installation could not read its own list of protected paths, so "
                      "nothing says what may be changed. platform_fault with that, and ask_person. "
                      "Nothing was done.")
    if hits:
        raise Refused(f"{', '.join(hits)}: a pipeline definition, the project's own file for "
                      f"the factory (`.beeverforge/project.yaml`) or a policy file, which only a "
                      f"person changes. Nothing was done.")


def _prune(work: Work, folder: Path) -> None:
    """The folders left empty, up to the bench's root and never the root."""
    while folder != work.bench:
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent


def _bench_done(ref: str, act: str, said_so: str) -> Done:
    """An edit of the bench, like the session's own: no try, no row the limits read, nothing on the
    card. `hand_in` is what is counted and told."""
    return Done(f"{said_so} `hand_in` carries it.", (Act(act, f"#{ref}", True, said_so),))


def remove_from_bench(desk: Desk, number: str, path: str) -> Done:
    """One file off the bench."""
    ref, work = _on_the_bench(desk, number)
    rel = _a_file_on_the_bench(work, ref, path)
    _not_only_a_persons(desk, [rel])
    try:
        (work.bench / rel).unlink()
    except OSError as exc:
        raise Refused(f"`{rel}` could not be removed ({exc.strerror}). Nothing was done.") from exc
    _prune(work, (work.bench / rel).parent)
    return _bench_done(ref, "remove_from_bench", f"Removed `{rel}` from the bench of #{ref}.")


def move_on_bench(desk: Desk, number: str, path: str, to: str) -> Done:
    """One file of the bench under another name."""
    ref, work = _on_the_bench(desk, number)
    rel = _a_file_on_the_bench(work, ref, path)
    new = _inside_the_bench(work, ref, to)
    source, target = work.bench / rel, work.bench / new
    if os.path.lexists(target):
        raise Refused(f"`{new}` is already on the bench of #{ref}. Nothing was done.")
    _not_only_a_persons(desk, [rel, new])
    # A PATH GIT IGNORES IS NOT COMMITTED: `hand_in` would carry the file's removal and not the
    # file, and the change would lose it with nobody having asked for that
    if _git(work, "check-ignore", "-q", "--", new)[0] == 0:
        raise Refused(f"`{new}` is a path git ignores in this repository, so `hand_in` would carry "
                      f"the removal of `{rel}` and not the file. Nothing was done.")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        source.rename(target)
    except OSError as exc:
        _prune(work, target.parent)
        raise Refused(f"`{rel}` could not be moved to `{new}` ({exc.strerror}). Nothing was "
                      f"done.") from exc
    _prune(work, source.parent)
    return _bench_done(ref, "move_on_bench", f"Moved `{rel}` to `{new}` on the bench of #{ref}.")


# ── what the role is told about them ────────────────────────────────────────────────────────────

NUMBER_OF_CARD = said(TEXT, "the card, as the board spells it")
WHY = said(TEXT, "the cause you found and why this act removes it, one or two sentences; it is "
                 "written on the card")
_CARD_ONLY = arguments({"number": NUMBER_OF_CARD}, ["number"])


def _tool(name: str, does: str, takes: dict, run, *, writes: bool = False) -> Tool:
    return Tool(name, does, takes, run, writes=writes)


TOOLS: tuple[Tool, ...] = (
    _tool("floor", "The whole floor: open cards with what each waits for, what runs or is stopped, "
          "what you did before. Read it first.", arguments(), floor),
    _tool("look", "One card whole: its text and history, the job on it and why it stopped, what "
          "the reviewer said, its change and the checks on it, what you already did and how many "
          "tries are left today.", _CARD_ONLY, look),
    _tool("read_log", "The log of the failed build of its change.", _CARD_ONLY, read_log),
    _tool("search", "Search what the product holds (documents, requirements, cards) by meaning "
          "and by exact terms, when there are too many to open. Read the hits before you rely on "
          "them.", arguments({"text": TEXT, "limit": NUMBER}, ["text"]), product.search),
    _tool("read_change", "The whole change (diff) of a card. A merge, and a `carry_on` that lets "
          "a change in, are of the head you read here: `look` is not a reading of it.",
          _CARD_ONLY, read_change),
    _tool("run_checks_again", "Run the failed checks of its change again on the same version: for "
          "a failure the change did not cause (a test that fails by chance, a service that did not "
          "answer). It costs one of the card's tries.",
          arguments({"number": NUMBER_OF_CARD, "why": WHY}, ["number", "why"]), run_checks_again,
          writes=True),
    _tool("wait_for_checks", "Wait until the checks of its change end, and read what they came to.",
          arguments({"number": NUMBER_OF_CARD, "minutes": NUMBER}, ["number"]), wait_for_checks),
    _tool("carry_on", "Let a stopped job go on from where it stood, when what stopped it is gone. "
          "`choice` picks one of the options it offered. It costs one try.",
          arguments({"number": NUMBER_OF_CARD, "why": WHY, "choice": TEXT}, ["number", "why"]),
          carry_on, writes=True),
    _tool("give_back", "Send the card back to the builder for another pass with your instruction "
          "as its brief: what is wrong, where, what it must do instead, and how it proves it. "
          "Possible from a stop at the merge and from a park; refused while a builder is working. "
          "It costs one try.",
          arguments({"number": NUMBER_OF_CARD, "instruction": TEXT, "why": WHY},
                    ["number", "instruction", "why"]), give_back, writes=True),
    _tool("correct_card", "Correct the text of a stopped or waiting card when the card is what is "
          "wrong: it contradicts the code, asks for what another card does, or has a criterion "
          "nothing can prove. Only the parts you give change. A criterion that the requirement "
          "the card cites promises is never taken away or reworded here: that is `ask_person` "
          "(it may leave this card once another card of that requirement carries it). "
          "`waits_for` is every card it waits for from now on (an empty list: nothing). "
          "`repository` is which of the product's repositories the card's change is made in.",
          arguments({"number": NUMBER_OF_CARD, "why": WHY, "title": TEXT, "objective": TEXT,
                     "criteria": product.CARD["properties"]["criteria"], "out_of_scope": TEXTS,
                     "context": product.CARD["properties"]["context"],
                     "how_to_build": product.CARD["properties"]["how_to_build"],
                     "waits_for": TEXTS,
                     "repository": TEXT},
                    ["number", "why"]), correct_card, writes=True),
    _tool("merge", "Let a finished change in. Refused unless every check is green NOW, it can be "
          "merged, it touches no pipeline, no `.beeverforge/project.yaml` (the project's own file "
          "for the factory) or policy file, you changed no test of it "
          "yourself, you read it whole (`read_change`) at the head it still has, and the project's "
          "own merge policy leaves nothing of it to a person. `checked`: each thing no test shows, "
          "and how you checked it; at least one.",
          arguments({"number": NUMBER_OF_CARD, "why": WHY, "checked": TEXTS},
                    ["number", "why", "checked"]), merge, writes=True),
    _tool("finish", "Take a card whose change is MERGED and that no job holds to its delivery: the "
          "deploy of its merge is watched, or the card is Done when the project declares nothing "
          "after the merge. Refused when the change is not merged or a job holds the card.",
          arguments({"number": NUMBER_OF_CARD, "why": WHY}, ["number", "why"]), finish,
          writes=True),
    _tool("run_deploy_again", "Run again what failed AFTER a merge, for a cause that passes by "
          "itself (a service that did not answer, a download that broke): the deploy of a card's "
          "merge commit (`number`), or a pipeline that is red on the main line (`pipeline`, its "
          "name as it was told to you). Refused while a later run is under way or when a later one "
          "went green. The card's deploy is then watched. It costs one of the card's tries.",
          arguments({"why": WHY, "number": NUMBER_OF_CARD, "pipeline": TEXT}, ["why"]),
          run_deploy_again, writes=True),
    _tool("put_aside", "Set a stopped card aside: its job ends, and the card says what it needs to "
          "start again. For a card that needs something you cannot give it now. At a merge that "
          "is a person's the change stays open as it is, and the next job on the card goes back "
          "to it. Always allowed.",
          arguments({"number": NUMBER_OF_CARD, "why": WHY, "what_is_needed": TEXT},
                    ["number", "why", "what_is_needed"]), put_aside, writes=True),
    _tool("write_cards", "Write a card that repairs something you found (a test that fails by "
          "chance, a broken main line). Set `fault` true. It goes to the backlog: `start` it.",
          next(t for t in PRODUCT_PARTS if t.name == "write_cards").takes, write_cards,
          writes=True),
    _tool("start", "Put cards in the queue, or back into it. `first`: before the ones that wait. "
          "A card that had stopped costs one try.",
          arguments({"cards": TEXTS, "why": WHY, "first": YES_OR_NO}, ["cards", "why"]), start,
          writes=True),
    _tool("ask_person", "Ask the person who wanted this card something only they can decide: what "
          "the product should do, never how. In business words, with the answer you would pick "
          "(`you_would_pick`, never empty) and, where it helps them decide, what you found "
          "(`what_you_found`). The card is set aside first, and they answer on it; at a merge "
          "that is a person's the question is added to what they read there, and nothing moves. "
          "Always allowed.",
          arguments({"number": NUMBER_OF_CARD, "question": TEXT, "you_would_pick": TEXT,
                     "what_you_found": TEXT},
                    ["number", "question", "you_would_pick"]), ask_person, writes=True),
    _tool("report_outside", "The cause is neither the change nor the factory, and somebody who "
          "runs it has to act: a disk that is full, a service that is down, an access that ended. "
          "They are told now, with the evidence, and the stop is theirs from here. Always allowed.",
          arguments({"what": TEXT, "evidence": TEXT, "what_must_be_done": TEXT, "number": TEXT},
                    ["what", "evidence", "what_must_be_done"]), report_outside, writes=True),
    _tool("answer_notice", "Settle a notice you were told of, with what you did about it and where "
          "that shows. Whoever raised it is told.",
          arguments({"notice_id": said(TEXT, "the notice, as N-…"), "what_you_did": TEXT,
                     "evidence": TEXT}, ["notice_id", "what_you_did", "evidence"]), answer_notice,
          writes=True),
    _tool("pass_on_notice", "Pass a notice on to the people it is for, when only they "
          "can settle it: what you found and tried, and what they must do. Always allowed.",
          arguments({"notice_id": said(TEXT, "the notice, as N-…"), "why": TEXT,
                     "what_they_must_do": TEXT}, ["notice_id", "why", "what_they_must_do"]),
          pass_on_notice, writes=True),
    _tool("platform_fault", "Report a misbehaviour of the factory itself to the people who run it, "
          "with the evidence and how you went around it. Always allowed.",
          arguments({"what": TEXT, "evidence": TEXT, "way_around": TEXT, "number": TEXT},
                    ["what", "evidence", "way_around"]), platform_fault, writes=True),
    _tool("take", "Take a card's change onto your bench (a folder you can edit) with the main line "
          "merged into it: for a conflict, or a small repair you can make faster than you can "
          "describe it. Do not change a test to make a check pass.", _CARD_ONLY, take,
          writes=True),
    _tool("hand_in", "Commit what is on your bench and push it to the card's change. Refused when "
          "markers are left, the change moved since you took it, or the bench changes a pipeline, "
          "the project's own file for the factory (`.beeverforge/project.yaml`) or a policy file. "
          "Test files you changed are "
          "written on the card with what they asserted before and after, and then the change "
          "cannot be merged by you. The independent reviewer reads what you pushed before anything "
          "is merged. It costs one try.",
          arguments({"number": NUMBER_OF_CARD, "what_you_did": said(
              TEXT, "what you changed and why, two or three sentences; it is the commit message "
                    "and is written on the card")}, ["number", "what_you_did"]), hand_in,
          writes=True),
    _tool("remove_from_bench", "Remove one file from your bench. Takes the card and the file's "
          "path inside the bench. Refused for a path outside the bench, a folder, and a pipeline, "
          "the project's own file for the factory or a policy file. `hand_in` carries the removal.",
          arguments({"number": NUMBER_OF_CARD, "path": TEXT}, ["number", "path"]),
          remove_from_bench, writes=True),
    _tool("move_on_bench", "Move or rename one file on your bench. Takes the card, the file's path "
          "and its new path, both inside the bench. Refused when the new path exists or is one "
          "git ignores, and for the same paths `remove_from_bench` refuses. `hand_in` carries it.",
          arguments({"number": NUMBER_OF_CARD, "path": TEXT, "to": TEXT},
                    ["number", "path", "to"]), move_on_bench, writes=True),
)

__all__ = ["TOOLS", "WORDS"]
