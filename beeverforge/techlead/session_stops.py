"""What the Tech Lead's session found when a turn changed nothing, told apart from a turn that
truly did nothing about its stop (#1294).

A REFUSAL IS AN ANSWER TOO (`roles/tool.py`), and some refusals are the right answer: a later run
already carries the change, so running an older one again would be wrong, not idle. Such a refusal
carries its own `Act`, `unchanged` (never `written`), so the session that reported it is not read
as having looked and done nothing (`techlead_session._told`); the stop waits for that run to end,
not for a person.
"""

from __future__ import annotations

from collections.abc import Callable

from beeverforge.roles.tool import Act, Refused


def read_again(read: Callable[[], object]) -> object:
    """`read()`, once more if it answers None (ADR-0003, "once more before anybody is called"): a
    difference, a list of protected files or anything else a build could not read the first time
    is read again before it is held as a person's for good."""
    found = read()
    return read() if found is None else found


def later_run_holds(where: str) -> Refused:
    """A later run already carries the change `where` names, so nothing is run again — the turn
    found the real cause, and is not treated as though it did nothing about the stop."""
    no = Refused(f"A later run is under way: {where}. It carries what was merged until then, and "
                 f"an older one is not put over it. Nothing was run. Look again when it ends.")
    no.acts = (Act("run_deploy_again", written=False, unchanged=True),)
    return no


def pickup_held_note(project, card: str = "") -> str:
    """What holds this project's pickup now, in the Tech Lead's own words — "" when nothing does,
    so `look` and `start` never leave a queued card's silence to be read as "the dispatcher skips
    the Tech Lead's cards" when a person is the one who must end the hold. With `card`, what holds
    that card's own repository too, when it is another of the product's (#1620)."""
    from beeverforge.roles import pickup_held

    held = pickup_held.of(project)
    if held is None and card:
        held = pickup_held.of_the_cards(project, [card])
    return f"\n{pickup_held.said(held)}" if held else ""


def refuse_its_own_retry(action: dict, ref: str, verb: str) -> None:
    """Refuse where the card's own job wakes by itself (a rate-limit or self-heal pause, never a
    person's) and says when (`wakes_at`): nothing about it goes to people while that timer still
    runs (I, #1294) — a turn about ANOTHER stop must not report or ask about this one first.
    `action` is the job's own, or `{}`, which never matches and never raises."""
    from datetime import UTC, datetime

    wakes_at = (action or {}).get("wakes_at")
    try:        # …A MOMENT ALREADY PAST IS NO RETRY THAT IS COMING: the Tech Lead tells it
        at = datetime.fromisoformat(str(wakes_at))
        ahead = (at if at.tzinfo else at.replace(tzinfo=UTC)) > datetime.now(UTC)
    except ValueError:
        ahead = bool(wakes_at)
    if (action or {}).get("kind") in ("rate_limit", "self_healing") and wakes_at and ahead:
        raise Refused(f"#{ref} runs again by itself at {wakes_at}. Nothing was {verb}.")


def stop_key_wake(ref: str, gate: dict, told: str, what: str):
    """The `Wake` `report_outside` hands a stop to people by: the job's own lead-marked wait, else
    this turn's own deploy key (`told`, from `desk.turn`) when it names `ref`'s deploy — never a
    fresh key of its own, so the same stop is not told twice by two different roads. None when
    neither names one; the caller then reports it as belonging to no card."""
    from beeverforge.roles.wakes import DEPLOY, JOB, Wake
    from beeverforge.runtime.temporal.vocabulary import LEAD_HAS_IT

    if ref and gate.get("lead") == LEAD_HAS_IT and gate.get("lead_since"):
        return Wake(key=f"{JOB}{ref}:{gate['lead_since']}", text=what, card=ref)
    if ref and told.startswith(f"{DEPLOY}{ref}:"):
        return Wake(key=told, text=what, card=ref)
    return None


#: A difference read for its suppressions and loosened checks is read whole, or not at all.
WHOLE_DIFF = 2_000_000


def diff_now_read(project, manifest, stands: dict, paths, *, after_a_pass: bool, diff=None):
    """What the project's policy leaves to a person of the stored reading — unless it is left ONLY
    because the diff could not be read THEN, and the Tech Lead has just read it fine: it decides on
    THIS reading instead, with the same bars as any reading (ADR-0003, "once more before anybody
    is called"), never on the stale "nothing was measured" of an unread diff. Unchanged when there
    was no diff hold, or `paths` is still None — a reading that read no difference merges
    nothing."""
    from beeverforge.contracts.run import RunResult
    from beeverforge.orchestrator.risk import assess as risk_assess
    from beeverforge.policy import protected
    from beeverforge.runtime import merge_asked

    held = merge_asked.what_holds(project, RunResult.model_validate(stands["result"]),
                                  manifest=manifest, after_a_pass=after_a_pass)
    if held is None or held.kind != "diff" or paths is None:
        return held
    hits, risk = protected.violations(list(paths), manifest), risk_assess(list(paths), manifest)
    text = diff() if callable(diff) else None
    if (risk.touched or text is None or len(text) >= WHOLE_DIFF
            or not text.lstrip().startswith("diff --git")):   # a list of paths is no diff
        # A COMPONENT'S OWN GATES NEVER RAN on a difference nobody could read (`touched` was
        # empty then), and suppressions and loosened checks are read off its text: unmeasured,
        # it is still a person's. Azure Repos answers `pr_diff` with the changed paths alone
        return held
    corrected = {**stands["result"], "diff_unreadable": False, "protected_hits": list(hits),
                "protected_count": len(hits), "touched_components": list(risk.touched),
                "undeclared_paths": list(risk.undeclared_paths),
                "undeclared_count": risk.undeclared_count}
    from beeverforge.orchestrator.machine import _what_the_diff_holds

    fresh = RunResult.model_validate(corrected)
    _what_the_diff_holds(fresh, text)
    return merge_asked.what_holds(project, fresh, manifest=manifest, after_a_pass=after_a_pass)
