"""A TURN OF THE PRODUCT ROLE THAT NOBODY SPOKE IN, IN A PLACE OF ITS OWN (ADR-0061).

THE FACTORY ASKS THE PRODUCT ROLE THINGS TOO: what a file nobody described is for, what the record
says about a question of the tech lead's, which cards an agreed requirement becomes. On a project
whose role is a session, the same role answers them, with the same page, the same memory and the
same tools, and never in a person's conversation:

  its own home     the session of such a turn is opened for it and is nobody's conversation. Nothing
                   it is told or says reaches the record of one, a person's message never waits for
                   it, and two of them run beside each other
  nobody's eyes    its conversation is one anybody could read (`factory:…`, a name no person's
                   thread may carry): so no tool hands it a line of a private conversation, and
                   what it answers is held against what was told in confidence before it is used
                   (`recollection.checked`)
  nothing kept     its home and the copy of the code it read are erased when it ends. A turn cut by
                   the worker going away keeps them, and the same turn run again goes on from there

What each is told, and what it may do, is its caller's (`asked_by_the_factory.py`, `breakdown.py`).
"""

from __future__ import annotations

import logging
import shutil
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from beeverforge.adapters.agent.base import converses
from beeverforge.roles import places, recollection, session
from beeverforge.roles.desk import Desk
from beeverforge.roles.running import Kept, Role, ask, lay_the_ground, one_turn_at_a_time

log = logging.getLogger("beeverforge.roles")

#: What the name of such a turn's place begins with (`conversation.RESERVED_PREFIXES` keeps every
#: person's thread off it).
FACTORY = "factory:"

#: How long the place of a turn whose worker never came back is kept, in seconds.
LEFT_BEHIND_S = 24 * 3600


class CannotBeAsked(RuntimeError):
    """The session could not be asked, or answered nothing that may be used. The words are for the
    log and for whoever runs the deployment."""


@dataclass(frozen=True)
class Place:
    """Where one such turn happens: the name it is filed under, and the folder of its session."""

    name: str
    home: Path

    @staticmethod
    def of(project, what: str) -> Place:
        name = f"{FACTORY}{what}"
        return Place(name=name, home=places.role_home(project, name))

    @staticmethod
    def new(project, what: str) -> Place:
        return Place.of(project, f"{what}:{uuid.uuid4().hex}")


def take(project, module, *, place: Place, turn: str, role: Role, about: str,
         said: Callable[[bool], str], via: str = "factory", unread: bool = False,
         agent=None) -> str:
    """One turn of the product role in `place`, and what it answered. `about` is what its memory is
    searched for, `said(again)` the factory's words to it, told whether this very turn was begun
    before and cut. RAISES `CannotBeAsked` when there is no answer, and what a Stop raises."""
    from beeverforge.product.semaphore import refuse_a_model_here

    refuse_a_model_here(role.phase)
    name = getattr(project, "name", "?")
    agent = agent if agent is not None else session._agent_of(module)
    if not converses(agent):
        kind = getattr(agent, "name", type(agent).__name__)
        log.error("BEEVERFORGE_ROLE_SESSION_UNAVAILABLE project=%s: `product.conversation` asks "
                  "for a session and the harness %s cannot hold one — choose `%s`, or another "
                  "harness for this role", name, kind, session.CLASSIC)
        raise CannotBeAsked(f"`product.conversation` asks for a session and the harness {kind} "
                            f"cannot hold one")
    _sweep(project)
    home = place.home
    again = (home / "session.json").is_file()
    desk = Desk(project, person="", conversation=place.name, turn=turn, home=home,
                shelf=places.shelf(project), via=via)
    watched = session._Watched(agent, desk)
    with one_turn_at_a_time(home):
        sandbox, ground, desk.ground = lay_the_ground(module, project, place.name)
        memory = recollection.of_a_message(project, thread=place.name, user="", message=about,
                                           module=module)
        plan = session._Plan(memory)
        ex = SimpleNamespace(project=project, module=module, thread=place.name, channel="",
                             user="", message=SimpleNamespace(id=turn))

        def words(opens: bool, kept: Kept) -> str:
            if plan.note and not opens:
                return plan.note
            plan.told = known = recollection.told(
                project, memory=plan.memory, thread=place.name, home=home, session=kept.session,
                opens=opens, last_here=None)
            did = session._done_so_far(desk)
            return "\n\n".join(x for x in (
                session._who_you_are(ex) if opens else "", known.text, known.bearing,
                said(again), f"Already done in this turn, by your tools. It stands:\n{did}"
                if did else "", plan.note) if x)

        def ask_once(note: str, _bare: bool) -> str:
            # (the ask with nothing held in confidence in front of it is the first one here: a
            # place anybody may read is never handed any)
            plan.note = note
            answered = ask(watched, role, desk, sandbox=sandbox, ground=ground, words=words)
            if answered and plan.told is not None:
                plan.told.keep(home)
            return answered

        text = ask_once("", False)
    if not text and not (unread and getattr(watched.ran, "ok", False)):
        raise CannotBeAsked(_why_nothing(watched.ran))
    return str(text).strip()


def _why_nothing(ran) -> str:
    """Why the session gave no answer, as its harness said it."""
    if ran is None:
        return "what people told in confidence could not be read, so nothing was asked"
    if getattr(ran, "ok", False):
        return "the session gave no answer that may be used"
    why = " ".join(str(getattr(ran, "summary", "") or "").split())[:300]
    return why or str(getattr(ran, "pause_reason", "") or "the session failed and said nothing")


def erase(project, module, place: Place) -> None:
    """The place of a turn that ended, gone: what its session was told, and the copy of the code it
    read. Best effort: what stays costs disk, and is swept later."""
    shutil.rmtree(place.home, ignore_errors=True)
    try:
        shutil.rmtree(places.ground(module.context().docs_path, project, place.name),
                      ignore_errors=True)
    except Exception as exc:  # noqa: BLE001 — a documents path that cannot be read keeps the copy
        log.info("the copy of the code of %s was not removed (%s)", place.name, str(exc)[:160])


def _sweep(project) -> None:
    """The places of turns whose worker went away and never came back, removed. The tech lead's
    home, beside them, is no such place: only a folder of this name is."""
    try:
        for one in (places.shelf(project) / "roles").iterdir():
            old = time.time() - one.stat().st_mtime > LEFT_BEHIND_S
            if old and one.name.startswith(FACTORY.replace(":", "_")):
                shutil.rmtree(one, ignore_errors=True)
    except FileNotFoundError:
        return
    except OSError as exc:
        log.info("the places left behind of %s were not swept (%s)",
                 getattr(project, "name", "?"), str(exc)[:160])
