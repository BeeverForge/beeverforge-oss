"""The action layer — everything a human can ask the factory to DO, written once (C-23).

WHAT WAS ACTUALLY WRONG. The Slack bot never calls the HTTP API: zero httpx, zero requests, zero
aiohttp. The two front ends were written independently against the same domain, and by the time
this card was opened they had drifted in ways nobody chose:

    resume          the panel passes the DecisionRequest option key; Slack hard-codes ""
                    → a job parked with a real question can be answered from the panel and only
                      resumed blindly from Slack, in a channel where the question was posted
    ack             exists in Slack, does not exist in the panel at all
    enable / scan    exist in the panel, do not exist in Slack
    approve_prod    two implementations — a durable signal and an in-process PromotionRunner —
                    reachable from one front end each, under names that suggest they are the same
    validation      the panel checks the ref shape; Slack checks nothing

None of that is a bug anybody wrote. It is what happens when a capability has no home, and it is
the manifesto's empty SDK box: there was no layer for a third front end to be written against, so
a third front end would have made it three.

WHAT THIS LAYER IS. A table of actions. Each takes values and `by: Actor`, returns an `Outcome`,
and speaks no transport: no HTTP status, no mrkdwn, no Slack block, no exception escaping. The
front ends become mappings — a route or a verb picks a name and renders the result.

WHAT IT IS NOT. It is not authorization (C-26 / #55): `Actor.admin` is still decided by whoever
carried the request, and this layer only carries and records it. It is not the conversational
tech-lead (C-24 / #52): `ask` and `diagnose` are catalogued here and their brains still live in
the Slack package until that card moves them. Both are deliberate — putting either in this card
would mean designing identity or the agent's memory model inside a refactor, and that is how a
refactor becomes a rewrite.

REACHING IT. Two universal transports dispatch the whole catalog by name:

    POST /api/act/{name}    the panel and anything holding its token
    beeverforge act <name> …  a shell on the host

and the named front-end paths (`/api/temporal/act`, the Slack verbs, `/api/projects/{n}/enabled`)
are mappings onto the same rows. That is the property the guards in
`tests/test_the_action_layer.py` hold: **every action is reachable from at least two transports and
implemented by none of them.**
"""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import hashlib
import inspect
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from beeverforge.actions.base import (
    AROUND_EVERY_ROW,
    BAD_PARAMETERS,
    BAD_REF,
    CODES,
    CONFLICT,
    DENIED,
    ENGINE_UNREACHABLE,
    FAILED,
    FLOOR,
    INVALID,
    NO_CODE_YET,
    NO_SUCH_PROJECT,
    NOT_FOUND,
    NOT_ROLE,
    NOT_THE_INSTALLATIONS,
    OK,
    OUT_OF_SCOPE,
    PRODUCT,
    RAISED,
    REASONS,
    REPORTED_NOTHING,
    SCOPES,
    STEP_ALREADY,
    STEP_DONE,
    STEP_FAILED,
    STEP_SKIPPED,
    STEP_STATES,
    SYSTEM,
    UNAVAILABLE,
    UNIMPLEMENTED,
    UNKNOWN_ACTION,
    ActionSpec,
    Actor,
    Outcome,
    done,
    failure_reference,
    no_project_sentence,
    not_moved_yet,
    refused,
    step,
)

log = logging.getLogger("beeverforge.actions")

__all__ = [
    "CATALOG", "CODES", "CONFLICT", "DENIED", "FAILED", "FLOOR", "INVALID", "NOT_FOUND", "OK",
    "PRODUCT", "REASONS", "SCOPES", "STEP_ALREADY", "STEP_DONE", "STEP_FAILED", "STEP_SKIPPED",
    "STEP_STATES", "SYSTEM", "UNAVAILABLE", "UNIMPLEMENTED", "ActionSpec", "Actor", "AnswerRow",
    "Outcome", "admit", "audit", "done", "names", "not_moved_yet", "perform", "proposable",
    "reasons", "refused", "row_for_answer", "row_for_staged", "run_staged",
    "spec", "step",
]


async def run_staged(*, project: str, by: Actor, token: str = "") -> Outcome:
    """Perform what the tech-lead staged for `project` — see `catalog.run_staged`.

    Re-exported lazily for the same reason `_Catalog` is: importing the implementations costs
    `temporalio`, and the panel is built to serve without the runtime extra."""
    from beeverforge.actions.catalog import run_staged as _run

    return await _run(project=project, by=by, token=token)


def _catalog() -> dict[str, ActionSpec]:
    from beeverforge.actions.catalog import CATALOG as rows

    return rows


class _Catalog:
    """A lazy mapping over `catalog.py`, so importing `beeverforge.actions` costs nothing.

    The catalog's implementations reach Temporal, the forge and the approver store. Importing them
    eagerly would put `temporalio` on the import path of every front end — including the panel,
    which is explicitly built to serve without the `runtime` extra installed. The bodies already
    import lazily; this keeps the module itself lazy too, so the guard tests can walk the table on
    a machine that has none of it.

    THAT PROMISE IS HELD BY A GUARD SINCE #178, because for a while it was only written down: the
    page's own words came from `view.py` and `workflow.py`, so `/` and `/api/floor` answered 500
    on exactly the install this paragraph describes. It asks every GET route in an interpreter
    where `temporalio` cannot be found:
    `tests/test_the_panel_serves_without_the_engines_client.py`."""

    def __getitem__(self, name: str) -> ActionSpec:
        return _catalog()[name]

    def __contains__(self, name: object) -> bool:
        return name in _catalog()

    def __iter__(self):
        return iter(_catalog())

    def __len__(self) -> int:
        return len(_catalog())

    def values(self):
        return _catalog().values()

    def items(self):
        return _catalog().items()

    def get(self, name: str, default=None):
        return _catalog().get(name, default)


#: The one table. Iterating it is how a front end lists what it can offer, and how the guards
#: check that every row is reachable.
CATALOG = _Catalog()


def names() -> tuple[str, ...]:
    """Every action, in catalog order — which is grouped by what an operator is doing, not
    alphabetical, because this is what `beeverforge act --list` prints."""
    return tuple(_catalog())


def spec(name: str) -> ActionSpec | None:
    return _catalog().get((name or "").strip().lower())


def waits_for_code(found: ActionSpec) -> bool:
    """Whether `perform` refuses this row for a project that started before its code (#992): it
    `needs_code` and it names a `project` to look at — a row that names none acts on no project's
    code and is never asked."""
    return found.needs_code and "project" in found.parameters


def _waiting_for_its_code(project: object, key: str) -> str:
    """The sentence a row that needs the code is refused with on a project that started before
    it — `""` for any other project, and for a name the registry cannot answer about: the row
    itself says "not registered" in its own words, and a registry that cannot be read is the row's
    to report, never this check's to swallow into a refusal about code."""
    from beeverforge.contracts.project import before_its_code, no_code_yet
    from beeverforge.registry import ProjectRegistry

    name = str(project or "").strip()
    if not name:
        return ""
    try:
        found = ProjectRegistry().get(name)
    except (KeyError, ValueError):
        return ""
    if not before_its_code(found):
        return ""
    return no_code_yet(name, key)


def reasons(name: str) -> tuple[str, ...]:
    """Every reason a refusal of `name` may carry in `data["reason"]` — what `perform` checks
    around the row, what the row's own code paths refuse with, and what the rows it hands back
    can say — in that order, each once. `()` for a name no row has.

    DERIVED HERE, NOT WRITTEN ON EACH ROW, for `perform`'s part: it is `perform`'s code that says
    them, so a copy of `not_admin` on every row would be one chance per row to forget the one
    that turns `needs_admin` off."""
    out: list[str] = []
    todo = [(name or "").strip().lower()]
    seen: set[str] = set()
    while todo:  # bounded: each row is visited once, and the catalogue is finite
        key = todo.pop(0)
        found = _catalog().get(key)
        if found is None or key in seen:
            continue
        seen.add(key)
        around = [r for r in AROUND_EVERY_ROW
                  if (r != BAD_REF or "issue" in found.parameters)
                  and (r != NOT_THE_INSTALLATIONS or found.installation)
                  and (r != NO_CODE_YET or waits_for_code(found))]
        out += [r for r in (*around, *found.refuses) if r not in out]
        todo += list(found.relays)
    return tuple(out)


#: What a proposal may CARRY. It was `{project, issue}` — a ticket and nothing else — because the
#: channel back was `[[SUGGEST verb #NN]]`, with nowhere to put a sentence. That dropped `adjust`,
#: and the consequence was the shape of the whole role: the tech-lead could propose that you throw
#: work away (`discard`) or rerun it blind (`resume`), and could not propose the one thing a senior
#: engineer actually says, which is WHAT TO CHANGE (#170).
#:
#: A SECRET IS STILL NOT ADDRESSABLE, and that is the line this set now draws. `_SECRET` below
#: names what may never travel through a proposal; a parameter outside it is prose a human reads on
#: the button before pressing it.
_ADDRESSABLE = frozenset({"project", "issue", "instruction"})


def proposable(by: Actor) -> tuple[str, ...]:
    """The actions this actor may perform AND the tech-lead may propose, in catalog order (#121).

    THREE FILTERS, ALL DERIVED, because the alternative is the sentence this replaces: the
    tech-lead's guidance said *"never suggest prod/merge actions"* — a rule written when the
    catalogue had no merge row. #120 added one, gated, reachable from the chat, and the guidance
    went on forbidding it. A hand-written list of verbs in a prompt is a second copy of the
    catalogue that nobody updates.

    1. **The asker's own credential**, by the SAME two checks `perform` applies and in the same
       order — scope, then admin. A credential that cannot press the button must not be told to
       ask for it; being handed an action and then refused is worse than not being offered it.
       `perform`'s third, the installation's (#741), is not asked here because no row it guards
       can pass (2): a proposal is never to add a project or revoke a person, and
       `tests/test_the_installation_is_changed_through_its_rows.py` holds that.
    2. **What a human could have typed.** A suggestion is a proposal somebody approves with one
       word, so it must be something they could have said themselves: the operator grammar
       (`contracts/commands.py`, which is `resume`/`skip` and deliberately excludes prod) and the
       floor matcher (`actions/floor_intents.py`, which is merge/discard/adjust). Rows like
       `start`, `diagnose` and `product_release` are addressable by a ticket and are NOT things
       the floor's own grammar accepts — which is exactly the line the old rule was reaching for.
    3. **What a proposal can carry** — see `_ADDRESSABLE`. This used to drop `adjust`, because
       the channel was one verb and one ticket wide. It carries an instruction now (#170), and the
       blast radius is closed by (2): `typeable` is `{adjust, discard, merge, resume, skip, stop}`,
       so relaxing this admits EXACTLY `adjust`. `approve_prod` and `promote` stay out where they
       already were — not in the floor grammar — rather than by this filter's accident.

    `ack` is deliberately absent from (2). It is a person saying they have seen something, and
    nobody can propose that on somebody else's behalf.
    """
    from beeverforge.actions.floor_intents import FLOOR_ROWS
    from beeverforge.contracts.commands import ACTION_OF

    typeable = set(ACTION_OF.values()) | set(FLOOR_ROWS.values())
    out: list[str] = []
    for name, found in _catalog().items():
        if name not in typeable:
            continue
        if not by.may_enter(found.scope):
            continue
        if not by.has_role(found.role):
            continue
        if set(found.required) - _ADDRESSABLE or "issue" not in found.required:
            continue
        out.append(name)
    return tuple(out)


#: Who is told that an action ran and succeeded (#641): the read models an action may have changed
#: are published once it has, by the process that holds them, without this layer knowing which.
_listeners: list[Callable[[str], None]] = []


def on_performed(listener: Callable[[str], None]) -> None:
    """Tell `listener(name)` after each action that succeeds. Registered once, by a process that
    publishes what actions change; a second registration of the same listener is ignored."""
    if listener not in _listeners:
        _listeners.append(listener)


def stop_telling(listener: Callable[[str], None]) -> None:
    """The listener is told no more (the process that registered it stopped serving)."""
    if listener in _listeners:
        _listeners.remove(listener)


def announce(name: str, outcome: Outcome) -> None:
    """Tell every listener that `name` succeeded. A REFUSED ACTION CHANGED NOTHING, so it tells no
    one; and a listener that raises is logged and never the action's failure."""
    if not outcome.ok:
        return
    for listener in list(_listeners):
        try:
            listener(name)
        except Exception as exc:  # telling who is listening never fails the action
            log.warning("a listener of action %s raised (%s)", name, str(exc)[:160])


def _policy_subject(by: Actor):
    from beeverforge.identity.base import Subject
    from beeverforge.policy.vocabulary import ROLES

    if by.subject is not None:
        return by.subject
    if by.roles:
        return Subject(id=str(by.id or ""), display=str(by.display or ""), via=str(by.via or ""),
                       roles=tuple(by.roles))
    if by.admin:
        return Subject(id=str(by.id or ""), display=str(by.display or ""), via=str(by.via or ""),
                       roles=ROLES)
    roles: tuple[str, ...] = ()
    if by.id or by.via == "product" or by.scopes is not None:
        roles = ("viewer", "requester")
        if by.scopes is not None and PRODUCT not in by.scopes:
            roles = ("viewer",)
    return Subject(id=str(by.id or ""), display=str(by.display or ""), via=str(by.via or ""),
                   roles=roles)


def _a_project_that_grants(by: Actor, subject, role: str):
    """A project whose own `roles:` give `subject` this role, for a row that names no project and
    answers about none (#263): the grant is theirs on that project, and the row has nothing of any
    project to keep from them. None when there is none, or the registry cannot be read."""
    from beeverforge.policy import authz
    from beeverforge.registry import ProjectRegistry

    try:
        return next((one for one in ProjectRegistry().list()
                     if (by.projects is None or by.may_touch(one.name))
                     and not authz._product_off(one)
                     and any(authz.satisfies(held, role)
                             for held in authz.roles_of(subject, one))), None)
    except Exception as exc:  # noqa: BLE001 — a grant that cannot be read grants nothing
        log.warning("the projects' roles could not be read for a row that names none (%s)",
                    type(exc).__name__)
        return None


def _policy_project(name: object):
    key = str(name or "").strip()
    if not key:
        return None
    try:
        from beeverforge.registry import ProjectRegistry

        return ProjectRegistry().get(key)
    except (KeyError, ValueError, OSError):
        pass
    try:
        from beeverforge.actions import catalog as _catalog

        _module, project, bad = _catalog._product_module(key, by=None)
        return None if bad is not None else project
    except (ImportError, KeyError, ValueError, OSError):
        return None


def _registry_unread() -> str:
    """Why the projects cannot be read, or "": `_policy_project` answers None for that and for a
    project nobody registered."""
    from beeverforge.registry import ProjectRegistry

    try:
        ProjectRegistry().list()
    except Exception as exc:  # noqa: BLE001 — unread is said, never answered as a refusal
        return f"the projects cannot be read just now ({type(exc).__name__}); nothing was done"
    return ""


def operates_its_product(by: Actor, project_grants) -> bool:
    """`authz.operates` for this actor (#489)."""
    from beeverforge.policy import authz

    return authz.operates(_policy_subject(by), project_grants)


def _old_way_approval(found, by: Actor, params: dict[str, object]) -> bool:
    """ADR-0057 D5 release 1: an approval presented as a login and password from the approver store
    is authenticated by the row itself, even though the row's role gate refused the credential's
    own roles — the shared panel token is `admin`, and `admin` never approves in its own name."""
    if getattr(found, "role", "") != "approver" or not params.get("password"):
        return False
    # …from a credential that could act on the floor before roles existed: a transport's own actor
    # that was neither an admin nor an operator was refused then, and is refused now
    if not (by.admin or by.has_role("operator")):
        return False
    if params.get("approver"):
        return True
    subject = getattr(by, "subject", None)
    return subject is not None and bool(getattr(subject, "known", False))


@dataclass(frozen=True)
class Admission:
    """One row's answer from the one admission function `perform` and `GET /api/v1/may` share."""

    allowed: bool
    reason: str = ""
    why: str = ""
    code: str = OK
    role: str = ""
    per_card: bool = False
    per_param: str = ""
    step_up: bool = False
    refusal: str = ""


def admit(found: ActionSpec, *, by: Actor, project: str = "", project_grants=None,
          on: dict | None = None) -> Admission:
    """Whether this actor may run this row, with the refusal reason and sentence (#1172).

    THE ONE DECISION: the area, the installation, the policy (`authz.may`), and the code the row
    waits for. `perform` calls it before running a row and `GET /api/v1/may` answers it for every
    row, so the two cannot disagree. A grant source the policy cannot read refuses `unavailable`,
    never "allowed" (ADR-0057 D1).
    """
    from beeverforge.policy import authz

    # A PRODUCT ADMIN OPERATING THEIR OWN PRODUCT (#489) enters the floor for these rows, on the
    # project that says so and no other; `authz.may` below decides the rest
    entered = by.may_enter(found.scope)
    if (not entered and found.name in authz.PRODUCT_OPERATOR_ROWS and project
            and (by.projects is None or by.may_touch(project))):
        grants = project_grants or _policy_project(project)
        unread = (authz.operator_grants_unread(_policy_subject(by), grants, env=os.environ)
                  if grants is not None else _registry_unread())
        if unread:
            return Admission(False, UNAVAILABLE, unread, UNAVAILABLE, found.role)
        entered = operates_its_product(by, grants)
    if not entered:
        remedy = ("ask somebody who administers this deployment" if found.installation
                  else f"ask somebody whose credential covers the {found.scope}")
        return Admission(False, OUT_OF_SCOPE, (
            f"this credential is scoped to {', '.join(sorted(by.scopes or ())) or 'nothing'} "
            f"and {found.name} belongs to the {found.scope}. Nothing was done — {remedy}."),
            DENIED, found.role)
    # A CONFINED CREDENTIAL IS REFUSED BEFORE ANY ROLE DECIDES (#1175): a row outside its projects
    # is answered as an unregistered project is; a row that names no project commits the whole
    # deployment, and every installation row is closed to it
    if by.projects is not None:
        refusal = _outside_the_confinement(found, by, project)
        if refusal:
            return Admission(False, NO_SUCH_PROJECT, refusal, NOT_FOUND, found.role)
    if found.installation and by.scopes is not None:
        return Admission(False, NOT_THE_INSTALLATIONS, (
            f"{found.name} changes this installation, which is the administrator's; this "
            f"credential is scoped to {', '.join(sorted(by.scopes)) or 'nothing'}. Nothing was "
            f"done — ask somebody who administers this deployment."), DENIED, found.role)
    subject = _policy_subject(by)
    if project_grants is None and project:
        project_grants = _policy_project(project)
    elif project_grants is None and found.no_project_data:
        project_grants = _a_project_that_grants(by, subject, found.role)
    decision = authz.may(subject, action=found, project=project_grants, on=on,
                         env=os.environ)
    if decision.unavailable:
        return Admission(False, UNAVAILABLE, decision.why, UNAVAILABLE, found.role)
    if not decision.allowed:
        return Admission(False, NOT_ROLE, decision.why, DENIED, found.role,
                         refusal=decision.refusal)
    if waits_for_code(found):
        waiting = _waiting_for_its_code(project, found.name)
        if waiting:
            return Admission(False, NO_CODE_YET, waiting, CONFLICT, found.role)
    return Admission(True, role=found.role, per_card=bool(found.per_card),
                     per_param=str(found.per_param or ""), step_up=bool(found.step_up))


def _outside_the_confinement(found: ActionSpec, by: Actor, project: str) -> str:
    """Why a confined caller may not run this row, or "" when the row names one of its projects."""
    named = str(project or "").strip() if "project" in found.parameters else ""
    if named and not by.may_touch(named):
        return no_project_sentence(named)
    if found.installation:
        return (f"{found.name} changes this installation, which a confined credential may not do "
                f"— nothing was done. Ask somebody with an unconfined credential.")
    if not named and not found.no_project_data:
        return (f"{found.name} names no project, and this credential is confined to "
                f"{', '.join(sorted(by.projects or ())) or 'no projects'} — nothing was done. Ask "
                f"somebody with an unconfined credential.")
    return ""


def audit(row: str, *, by: Actor, project: str, outcome: Outcome) -> None:
    """One audit line and one durable record, in `perform`'s shape, for a write route outside it
    (#1173, #43). It writes the store, so an `async` caller runs it off the event loop.

    Never carries a person's words, a file's name or a credential: only the actor, the row, the
    project and the outcome."""
    label = str(getattr(by, "label", "") or "")
    log.info("action=%s by=%s%s ok=%s code=%s params=%s", row, by,
             f" label={label!r}" if label else "", outcome.ok, outcome.code or "-",
             _loggable(row, {"project": project}, outcome))
    _record(row, by=by, params={"project": project}, outcome=outcome)


def _record(key: str, *, by: Actor, params: dict[str, object], outcome: Outcome) -> None:
    """The durable audit record of one call (#43). A record that cannot be built or written is
    logged and never fails the action."""
    from beeverforge.observability import audit as _audit

    try:
        _audit.emit(_audit.make_record(
            action=key, by=by, params=_loggable(key, params, outcome),
            ok=outcome.ok, code=outcome.code,
            reason="" if outcome.ok else str(outcome.data.get("reason") or "")))
    except Exception as exc:  # noqa: BLE001 — the action's answer stands whatever it did
        log.warning("could not build the audit record for %s (%s)", key, str(exc)[:160])


async def _call_context(found: ActionSpec, params: dict[str, object], by: Actor):
    """The card or conversation a per-card/per-parameter row's admission answers for (#1174)."""
    if not (found.per_card or found.per_param):
        return None
    try:
        from beeverforge.actions import catalog

        return await catalog.admission_context(found, params, by)
    except Exception as exc:  # noqa: BLE001 — the row itself still asks its own board
        log.info("could not read the call context for %s (%s); the row asks its own board",
                 found.name, type(exc).__name__)
        return None


#: The catalogue row a staged product proposal's confirmation runs (#1173). The answer route asks
#: the policy for this row, exactly as if the act were performed through `POST /api/act/{name}`.
_STAGED_ROWS = {
    "draft": "product_propose", "accept": "product_accept", "drop": "product_drop",
    "breakdown": "product_break_down", "decision": "product_record_decision",
    "queue": "product_promote", "reorder": "product_reorder", "defect": "product_file_defect",
    "ticket": "product_file_ticket", "close": "product_close_card",
    "correct": "product_correct_card", "align": "product_align_card",
    "waits": "product_correct_split", "adjust": "product_adjust",
    "accept_change": "product_accept_change", "fact": "product_note_fact",
    "refine": "product_refine_card", "file": "product_file_attachment",
    "instruct": "product_adjust", "manual_verify": "product_accept_change",
    "tl_answer": "product_answer", "tests": "product_answer",
}


def row_for_staged(entry: dict | None) -> str:
    """The row a staged proposal runs, for `POST /api/messages/{project}/answer` (#1173)."""
    if not isinstance(entry, dict):
        return "product_answer"
    kind = str(entry.get("kind") or "draft")
    if kind == "batch":
        kind = str(entry.get("of") or "draft")
    elif kind == "together":
        parts = entry.get("parts") or []
        return row_for_staged(parts[0]) if parts and isinstance(parts[0], dict) \
            else "product_answer"
    return _STAGED_ROWS.get(kind, "product_say")


@dataclass(frozen=True)
class AnswerRow:
    """What the answer to one waiting question is admitted as (`row_for_answer`)."""

    action: str
    #: The one card that row's decision depends on, "" when it depends on none or on several.
    issue: str = ""
    #: Who the proposal was staged for, as `admit` takes it; None when nothing readable is staged.
    #: For the admission alone: it is a person's id, and no read serves it. NOT WHO ASKED FOR THE
    #: CARD, which is what `GET /api/v1/may` decides by when it is asked with `issue`.
    on: dict[str, str] | None = None


def row_for_answer(token: str, payload: str = "") -> AnswerRow:
    """What the answer to a waiting question is admitted as: the staged proposal's own row,
    `notice_answer` for a notice to the operators (the row `/api/act` answers it by, so the two
    doors ask for the same role), `ask` for any other question that stages nothing.

    ONE READING FOR THE QUESTION AND ITS ANSWER: `GET /api/v1/messages/{project}` names this row on
    each question that waits, and `POST /api/messages/{project}/answer` is admitted as it, so a page
    that asks `GET /api/v1/may` about the row it was told asks about the one that will decide.

    THE SAME FOR EVERY OPTION: a yes and a no are admitted as one row, which is why it is said of
    the question and not of each of its options. A proposal that cannot be read is `product_answer`,
    and the gate behind it refuses it."""
    if "|" not in token:
        from beeverforge.ops import notice

        return AnswerRow("notice_answer" if token.startswith(notice.TOKEN) else "ask")
    entry = None
    if payload:
        try:
            from beeverforge.product.staging import _thaw

            entry = _thaw(payload)
        except Exception as exc:  # noqa: BLE001 — the gate refuses the unreadable proposal
            log.info("a staged proposal could not be read for admission (%s)", type(exc).__name__)
    row = row_for_staged(entry)
    if not entry:
        return AnswerRow(row)
    return AnswerRow(row, issue=_card_decided_on(row, entry),
                     on={"requester": str(entry.get("requester") or entry.get("asked_by") or "")})


def _card_decided_on(row: str, entry: dict) -> str:
    """The one card `row`'s decision depends on in what is staged, or "". WHICH ROWS DEPEND ON ONE
    IS THE CATALOGUE'S TO SAY (`ActionSpec.per_card`), never a list kept here."""
    found = spec(row)
    if found is None or not found.per_card:
        return ""
    from beeverforge.contracts.refs import canonical_ref

    kind = str(entry.get("kind") or "")
    if kind in ("batch", "together"):
        # SEVERAL DECISIONS UNDER ONE ANSWER: a card is named only when every one is about it
        inside = entry.get("items" if kind == "batch" else "parts")
        cards = {_card_decided_on(row, one) for one in (inside if isinstance(inside, list) else [])
                 if isinstance(one, dict)}
        return cards.pop() if len(cards) == 1 else ""
    # A CARD A PERSON VERIFIES IS IN `card`: its `number` is the requirement's when a breakdown
    # asked (`confirm.asked_after_a_breakdown`). Elsewhere `card` is a card's text, or absent.
    return canonical_ref(entry.get("card" if kind == "manual_verify" else "number"))


def admit_answer(token: str, payload: str = "", *, by: Actor,
                 project: str) -> tuple[AnswerRow, Admission]:
    """Whether this actor's answer to a waiting question is admitted, and as which row. The answer's
    route and `GET /api/v1/may?question=` both ask this, so what a page is told is what decides."""
    admitted = row_for_answer(token, payload)
    found = _catalog().get(admitted.action) or _catalog()["product_answer"]
    return admitted, admit(found, by=by, project=project, on=admitted.on)


#: The rows `read_unrecorded` runs: reads alone, each named here.
_WATCHED_READS = frozenset({"product_sessions"})


async def read_unrecorded(name: str, /, *, by: Actor, project: str) -> Outcome:
    """A read row run on a clock while `by` watches, under the admission `perform` asks. NO LINE AND
    NO AUDIT RECORD: nobody asked for it at that moment, and the trail says who asked for what."""
    from beeverforge.policy import authz

    if name not in _WATCHED_READS:
        raise ValueError(f"{name} is run by `perform`, which records it")
    found = _catalog()[name]
    grants = await asyncio.to_thread(_policy_project, project)
    got = admit(found, by=by, project=project, project_grants=grants)
    if not got.allowed:
        return refused(got.code, got.why, reason=got.reason)
    roles = frozenset(authz.roles_of(_policy_subject(by), grants, env=os.environ))
    return await found.run(by=replace(by, roles=roles), project=project)


def _with_audit_record(call):
    """Wrap `perform` so every return path leaves one durable audit record (#43).

    The record is built after the row's own Outcome comes back — allowed or refused, early or
    after the runner — with the transport's correlation id (taken from the request header, the
    CLI's generated id, or one generated here), inside a context the job's events read. A sink
    that cannot write is logged and never fails the action."""
    @functools.wraps(call)
    async def audited(name: str, /, *, by: Actor, **params: object) -> Outcome:
        from beeverforge.observability import audit as _audit

        key = (name or "").strip().lower()
        correlation_id = (_audit.sanitize_correlation_id(getattr(by, "correlation_id", ""))
                          or _audit.new_correlation_id())
        actor = dataclasses.replace(by, correlation_id=correlation_id)
        with _audit.correlation_scope(correlation_id):
            outcome = await call(name, by=actor, **params)
        # OFF THE LOOP: it reads the registry and writes the store, and a locked store waits
        recorded = params
        named = str(params.get("project") or "").strip()
        if named and actor.projects is not None and not actor.may_touch(named):
            # a project outside the confinement is not written down, so the row is the same whether
            # it is registered or not: the registry is not asked, and no product is read from it
            recorded = {k: v for k, v in params.items() if k != "project"}
        await asyncio.to_thread(_record, key, by=actor, params=recorded, outcome=outcome)
        return outcome

    return audited


@_with_audit_record
async def perform(name: str, /, *, by: Actor, **params: object) -> Outcome:
    """Run one action. Always returns an `Outcome`; only what is not an `Exception` passes through.

    That is a cancellation, an interrupt or an exit (`CancelledError`, `KeyboardInterrupt`,
    `SystemExit`, `GeneratorExit`): they are the caller's, never an outcome, so the outer guard
    catches `Exception` and must not be widened to `BaseException`.

    An exception raised outside the row's own guard (the catalog failing to import, a parameter
    check that breaks) is answered as a row's exception is: `failed`, reason `raised`, with a
    reference that names its one logged traceback (#207).

    THE SIX THINGS THAT HAPPEN HERE RATHER THAN IN THREE FRONT ENDS:

    1. **The name is resolved**, and an unknown one is refused with the list of what exists —
       the registry rule this codebase already holds everywhere else (`adapters/*/registry.py`).
    2. **Parameters are checked** against the spec, in both directions. A missing one is named; so
       is an unexpected one, because a front end that renames a field and keeps working silently
       is how `image=` came to be omitted at all four job-launch sites (see
       `a-negative-guard-needs-a-positive-twin`).
    3. **A ticket ref is normalised once.** `#189` and `189` are the same ticket, and until now the
       panel knew that and Slack did not.
    4. **`needs_admin` is enforced.** Slack had this gate, the panel had a token, the CLI had
       nothing; now the three answers meet in `Actor.admin` and the decision is made in one place.
       So is a row's `installation`: only an unscoped credential changes the deployment itself.
    5. **A row that needs the code waits for it** (`ActionSpec.needs_code`, #992): on a project
       whose product started before its code it is refused by name, naming the first source.
    6. **Everything is logged with the actor**, whatever the result. This is the audit line — the
       first time this platform can say who asked for a thing, which is the question an enterprise
       security review opens with.

    NEVER RAISING IS NOT POLITENESS. Both front ends already have a hard must-always-reply rule,
    and both implemented it by wrapping every call in `except Exception`. Doing it here means an
    action author cannot forget, and means the exception's real message survives — `first_message`
    walks the chain, because an error crossing a Temporal activity boundary otherwise arrives as
    the fixed string "Activity task failed" (#66).
    """
    key = (name or "").strip().lower()
    # THE OUTER GUARD (#207): what breaks before or after the row's own guard, the catalog
    # failing to import or a parameter check that breaks, is the same named answer a row's
    # exception gets, not a raise that a route turns into an unhandled 500.
    try:
        found = _catalog().get(key)
        if found is None:
            return refused(
                NOT_FOUND,
                f"there is no action called {name!r} — this deployment does: " + ", ".join(names()),
                reason=UNKNOWN_ACTION,
            )

        problem = _check_params(found, params)
        if problem:
            return refused(INVALID, problem, reason=BAD_PARAMETERS)

        if "issue" in params:
            ref, bad = _clean_ref(str(params["issue"]))
            if bad:
                return refused(INVALID, bad, reason=BAD_REF)
            params["issue"] = ref

        # THE SAME ADMISSION THE READ (`GET /api/v1/may`) ASKS (#1172): area, installation, the
        # policy, and the code a row waits for, in one function. The card context, where a row
        # depends on one (#1174), is read once here and given to that same function.
        # …and no card of a project outside a confinement is read on the way to refusing it
        outside = by.projects is not None and bool(
            _outside_the_confinement(found, by, str(params.get("project") or "")))
        on = None if outside else await _call_context(found, params, by)
        project_grants = None if outside else _policy_project(params.get("project"))
        got = admit(found, by=by, project=str(params.get("project") or ""),
                    project_grants=project_grants, on=on)
        # ADR-0057 D5 release 1: a name and password from the approver store are authenticated by
        # the row itself, so the role the credential lacks does not refuse them here
        if not got.allowed and not (got.reason in (NOT_ROLE, UNAVAILABLE)
                                    and _old_way_approval(found, by, params)):
            if got.reason == NO_SUCH_PROJECT:
                # the act's own line, without the project's name: the log is no oracle either
                label = str(getattr(by, "label", "") or "")
                shown = {k: v for k, v in params.items() if k != "project"}
                log.info("action=%s by=%s%s ok=False code=%s params=%s", key, by,
                         f" label={label!r}" if label else "", NOT_FOUND, _loggable(key, shown))
            elif got.reason == OUT_OF_SCOPE:
                log.warning("DENIED_SCOPE %s (%s) by %s (%s)", key, found.scope, by,
                            _loggable(key, params))
            elif got.reason == NOT_THE_INSTALLATIONS:
                log.warning("DENIED_INSTALLATION %s by %s (%s)", key, by,
                            _loggable(key, params))
            elif got.reason == NO_CODE_YET:
                log.info("NO_CODE_YET %s by %s (%s)", key, by, _loggable(key, params))
            elif got.reason == UNAVAILABLE:
                log.warning("DENIED_UNAVAILABLE %s by %s (%s)", key, by,
                            _loggable(key, params))
            else:
                log.warning("DENIED %s by %s (%s)", key, by, _loggable(key, params))
            extra = {"role": found.role} if got.reason == NOT_ROLE else {}
            if got.refusal:
                extra["refusal"] = got.refusal
            return refused(got.code, got.why, reason=got.reason, **extra)
        from beeverforge.policy import authz

        subject = _policy_subject(by)
        by = replace(by, roles=frozenset(authz.roles_of(subject, project_grants,
                                                         env=os.environ)))

        from beeverforge.runtime.temporal.vocabulary import EngineUnreachable

        try:
            outcome = await found.run(by=by, **params)
        except EngineUnreachable as exc:
            # NOT A FAILURE OF THE ACTION, a state of the deployment (#674): the engine did not
            # answer in time. FAILED is a 500 and a traceback; this is the panel's 503 and one line.
            log.warning("action %s by %s: the engine did not answer (%s)", key, by, exc)
            return refused(UNAVAILABLE, f"could not {key}: {exc}", reason=ENGINE_UNREACHABLE)
        except Exception as exc:  # noqa: BLE001 - an action must never take its caller down
            # THE REFERENCE IS IN THE LINE AND IN THE ANSWER (#908), so the person who reads "could
            # not …" can hand an operator the one traceback that is theirs; before, the answer named
            # nothing the log could be searched for.
            reference = failure_reference()
            log.exception("action %s raised for %s reference=%s", key, by, reference)
            return refused(FAILED, f"could not {key}: {_why(exc)}", reason=RAISED,
                           reference=reference)
        if not isinstance(outcome, Outcome):  # an action that returns None is a silent success (F5)
            log.error("action %s returned %r, not an Outcome", key, type(outcome).__name__)
            return refused(
                FAILED,
                f"'{key}' did not report what it did — treat this as a failure and check the logs "
                f"before assuming it happened.",
                reason=REPORTED_NOTHING,
            )
        if not outcome.ok and outcome.data.get("reason") not in reasons(key):
            # THE ANSWER STANDS — it is the row's, and rewriting it here would hide the very word
            # the caller needs to report. The guards in `tests/test_the_action_layer.py` read every
            # row's refusals off its source; this is for the one they could not see.
            log.error("action %s refused with an undeclared reason %r — it declares %s", key,
                      outcome.data.get("reason"), ", ".join(reasons(key)))
        # A LABEL IS PRINTED AS ONE (`Actor.label`): what an anonymous caller says it is, beside the
        # credential it used — never in `by=`, which is who that credential is.
        label = str(getattr(by, "label", "") or "")
        log.info("action=%s by=%s%s ok=%s code=%s params=%s", key, by,
                 f" label={label!r}" if label else "", outcome.ok, outcome.code or "-",
                 _loggable(key, params, outcome))
        announce(key, outcome)
        return outcome
    except asyncio.CancelledError:
        raise  # a cancellation is the caller's, never an outcome
    except Exception as exc:
        reference = failure_reference()
        log.exception("action %s raised outside its guard for %s reference=%s", key, by,
                      reference)
        return refused(FAILED, f"could not {key}: {_why(exc)}", reason=RAISED,
                       reference=reference)


#: Parameters whose VALUE must never reach a log line. `approve_prod` and `promote` take the
#: approver's password, and this module writes an audit line on every call including the refusals —
#: which is precisely the path a wrong password takes.
_SECRET = frozenset({"password", "proof", "token", "secret", "key", "credential"})

#: What a log line holds of a person's words (#205): how much was said and a digest that proves
#: which words, never the words. A message refused at the gate, or accepted, is not something a log
#: line a deployment ships off the host should hold.
#: The ONLY parameters whose value a log line prints as given (#205): ids, numbers, enums, booleans,
#: and project, issue, repository and board names. The list fails closed: a parameter that is not
#: here is digested whatever it is called, so a new parameter that takes a person's words is never
#: logged whole by omission. `tests/test_a_refused_message_reaches_no_log_line.py` walks the catalog
#: and fails on a string parameter that is neither listed here nor digested, and on one listed here
#: that a row describes as words.
#: `capability` and `origin` are not here (#206): a capability's slug is the client's business
#: statement spelled with hyphens, and an import's origin is "where it came from, in a few words".
_SAFE = frozenset({
    "accept", "ado_project", "agent_name", "approver", "archive", "auto_start", "before", "board",
    "board_number", "board_owner", "card", "choice", "ci", "column", "cpus",
    "docs_repo", "durable", "enabled", "force", "head", "hours", "image", "in_favour_of", "issue",
    "labels", "language", "limit", "memory", "message_id", "model", "network", "number", "numbers",
    "organization", "override", "path", "people", "pickup", "pr", "product", "project", "projects",
    "promote",
    "provider", "ref", "replace", "repo", "repo_path", "repository", "required", "role", "room",
    "sandbox", "session", "severity", "source", "target", "thread", "token_env", "unit", "version",
    "wait", "work_item_type", "write", "yes",
    # what a project runs, one word of a closed list (`ops/modes.py`); its `why` is digested
    "conversation", "mode",
})


def _words(value: object) -> dict[str, object]:
    """The audit record's view of free text: its length and its digest, from one computation."""
    text = value if isinstance(value, str) else repr(value)
    return {"chars": len(text), "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def _why(exc: Exception) -> str:
    """What the refusal says an action died of — the install, when the install is what is missing.

    THE ROWS THAT ARE THE ENGINE'S IMPORT ITS MODULES INSIDE THEIR BODIES, by design: that is what
    keeps `temporalio` off every front end's import path (see `_Catalog`). So on an install made
    without the `runtime` extra, `start`, `stop`, `approve` and the rest raise here, and the person
    read `could not start: No module named 'temporalio'` — a cause with no remedy. The catch-all
    above is the one guard all of them share, so it is the one place that names the install:
    `host.CLIENT_MISSING`, the sentence every other surface gives for that condition (#178)."""
    from beeverforge.runtime.host import CLIENT_MISSING, the_client_is_what_is_missing
    from beeverforge.util.causes import first_message

    # The chain, not only its head: a row that wraps its own failures still died of the import.
    link: BaseException | None = exc
    for _ in range(8):  # bounded: a chain is short, and a hand-built cyclic one must not spin
        if link is None:
            break
        if the_client_is_what_is_missing(link):
            return CLIENT_MISSING
        link = link.__cause__ or link.__context__
    return first_message(exc)


def _says(value: object) -> bool:
    """Whether a value can hold a person's words: any non-empty string, list or object."""
    return isinstance(value, (str, list, tuple, dict)) and bool(value)


def _loggable(key: str, params: dict[str, object],
              outcome: Outcome | None = None) -> dict[str, object]:
    """What `perform` writes of a call's parameters, on the line of what ran and on every refusal's.

    WHAT IS PRINTED AS GIVEN IS STILL SCRUBBED (#206): `target`, `repo_path`, `docs_repo` and
    `source` take an address, and one written with its credential was logged with it."""
    from beeverforge.runtime.failure_evidence import as_typed

    out = {k: ("***" if k in _SECRET else v if k in _SAFE or not _says(v) else _words(v))
           for k, v in params.items()}
    if (key in ("project_set_box_image", "box_prove") and _says(params.get("image"))
            and not (outcome is not None and outcome.ok)):
        # A REFUSED IMAGE IS NOT REPEATED (#665), in the log or the audit: it may be a host nobody
        # here named, or a value pasted into the wrong field
        out["image"] = _words(params["image"])
    if key == "product_people_set" and "people" in out:
        # THE COUNTS, THE DIGEST AND THE PEOPLE CHANGED (#528): the line is the record of who was
        # added and removed; the list as a whole is not repeated, and no credential is in it
        from beeverforge.product.people import loggable

        said = outcome.data if outcome is not None and outcome.ok else {}
        out["people"] = loggable(out["people"], {r: said[r] for r in ("admins", "engineers")
                                                 if r in said})
    if key == "product_handoff_submit" and outcome is not None:
        # WHAT WAS SUBMITTED: the row is handed an upload's throwaway name, so the record names
        # the reference the submission is followed by, a refused one's too
        out["reference"] = str(outcome.data.get("reference") or "")
    if key == "claim_release" and outcome is not None and outcome.ok:
        # WHOSE CLAIM WAS FREED (#750): the one release that is not the holder's is audited with
        # the holder it had, on the line that names who released it
        out["previous"] = str(outcome.data.get("previous") or "")
    if key in ("approve_prod", "promote") and outcome is not None and outcome.ok:
        # WHO APPROVED, AS THE RELEASE RECORDS THEM: the signed-in person's id, or a login from the
        # approver store with `via` beside it (ADR-0057 D5) — not the `approver` that was typed,
        # which a signed-in person's approval does not use
        out["approved_by"] = str(outcome.data.get("approver") or "")
        if outcome.data.get("via"):
            out["via"] = str(outcome.data["via"])
    if key in ("project_memory_export", "project_memory_import") and outcome is not None:
        # WHAT WAS CARRIED, LAYER BY LAYER: the counts an export wrote or an import restored, and
        # what an import found already here — never a row of the memory itself
        for carried in ("counts", "present"):
            if carried in outcome.data:
                out[carried] = outcome.data[carried]
    return {name: as_typed(value) for name, value in out.items()}


def _check_params(found: ActionSpec, params: dict[str, object]) -> str:
    missing = [p for p in found.required if p not in params or params[p] in (None, "")]
    if missing:
        return (f"'{found.name}' needs {', '.join(missing)} — it takes "
                + ", ".join(found.parameters) + ".")
    unexpected = [p for p in params if p not in found.parameters]
    if unexpected:
        return (f"'{found.name}' does not take {', '.join(sorted(unexpected))} — it takes "
                + (", ".join(found.parameters) or "no parameters") + ".")
    declared = _declared_types(found)
    for p in found.parameters:
        if p not in params or declared.get(p) not in _ACCEPTS:
            continue
        word, accepted = _ACCEPTS[declared[p]]
        if accepted and not isinstance(params[p], accepted):
            return (f"'{found.name}' takes {p} as {word}, not "
                    f"{_KIND.get(type(params[p]), 'a value of another kind')} — nothing was done.")
    return ""


#: How a refusal names the value it was given: in the caller's terms (the panel sends JSON, not
#: Python), with the article in the word, never a Python class name. Looked up by exact type, so a
#: `bool` is never read as the `int` it subclasses.
_KIND: dict[type, str] = {
    list: "a list", dict: "an object", int: "a number", float: "a number",
    str: "a string", bool: "true or false",
}


#: Every type a row's runner declares, with what a value for it must be: `(how the refusal names
#: the type, the classes it accepts)`. An empty tuple accepts anything (`object`).
#:
#: A `str` parameter accepts any scalar, not only `str`: the CLI turns `true`/`false` into
#: booleans and ticket numbers arrive as ints, and the rows pass those through `str()`. A `bool`
#: parameter accepts only a boolean: the CLI already sends `true`/`false` as one, and a string
#: such as "no" would reach `bool()` and mean yes. `None` stays what an optional value may be.
#: `tests/test_a_parameter_of_the_wrong_type_is_refused.py` fails when a row declares a type
#: missing here.
_STR = ("a string", (str, int, float, bool, type(None)))
_BOOL = ("true or false", (bool, type(None)))
_ANY = ("anything", ())
_ACCEPTS: dict[object, tuple[str, tuple[type, ...]]] = {
    "str": _STR, str: _STR, "bool": _BOOL, bool: _BOOL, "object": _ANY, object: _ANY,
}


def _declared_types(found: ActionSpec) -> dict[str, object]:
    """The annotation the row's runner declares for each parameter, as written.

    catalog.py uses `from __future__ import annotations`, so these are usually strings ("str").
    Never resolved with `get_type_hints`, which would chase `Actor`/`Outcome` and can raise; and
    a runner without a readable signature is simply not checked, because `perform` never raises.
    """
    try:
        sig = inspect.signature(found.run)
    except (TypeError, ValueError):
        return {}
    return {name: prm.annotation for name, prm in sig.parameters.items()
            if isinstance(prm.annotation, (str, type))}


#: What a tracker actually calls a ticket: `189` (GitHub, optionally `#`-prefixed), `CONT-412`
#: (Jira), `1234` (Azure DevOps). Letters, digits, one kind of separator, nothing else.
#:
#: Lifted verbatim from `api/app.py::_valid_issue`, which is the point: the panel held this and
#: Slack held nothing, so a ref typed in a channel went straight into a Temporal workflow id. The
#: bound matters for the same reason it did there — a ref becomes part of a workflow id and, via
#: `paths.journal_stem`, part of a filename.
_ISSUE_RE = re.compile(r"^[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*$")
#: …and the same ref carrying the repository it lives in (C-18): `owner/name#189`. One product can
#: own several repositories, so on a multi-repo board a bare number names no single ticket. Kept as
#: a SECOND, fully-anchored pattern rather than by loosening the first: `/` and `#` reach a
#: workflow id and a filename, and the way to allow exactly two segments and one hash is to spell
#: that out, not to add characters to a class and hope.
_REPO_PATTERN = r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*"
_QUALIFIED_RE = re.compile(rf"^{_REPO_PATTERN}#[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*$")
#: A repository named without a ticket (`box_prove --repo`). Built from the same part as the
#: qualified form rather than cut out of its compiled text, so the two cannot drift apart.
_REPO_RE = re.compile(rf"^{_REPO_PATTERN}$")
#: …and the other spellings a product's `sources:` takes for one: the bare name a local forge and
#: Azure Repos use, and Azure's whole coordinate (`organisation/project/name`). Read only against
#: what the product declares: a bare word nobody declared is a slip, not a repository.
_REPO_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_DECLARED_REPO_RE = re.compile(rf"^{_REPO_SEGMENT}(?:/{_REPO_SEGMENT}){{0,2}}$")
_ISSUE_MAX = 64
#: The qualified form needs room for `owner/name#` on top of the ref itself. A SEPARATE bound, so
#: widening it here cannot quietly widen what a bare ref may be — the bound is what keeps a ref
#: from becoming an unreasonable workflow id or filename, and each shape deserves its own.
_QUALIFIED_MAX = 160
#: A repository named alone is bounded by what a qualified ref leaves once the shortest `#ref` is
#: on it: one accepted here is never one the qualified bound then refuses on its cards.
_REPO_MAX = _QUALIFIED_MAX - len("#0")


def _clean_ref(issue: str) -> tuple[str, str]:
    """`(ref, problem)` — the provider's own ref without the decoration a human types.

    `#189` and `189` must not be two tickets. The panel already knew that in `_valid_issue`; Slack
    passed whatever was typed straight into a Temporal workflow id, so `skip #250` and `skip 250`
    addressed different workflows and only one of them existed.

    REJECTING IS STILL WORTH DOING even though `paths.py` neutralises a hostile ref on its own
    (C-06a). This is where there is somebody to tell: a sentence naming the problem beats a job
    launched against a ref no provider will ever recognise, which surfaces minutes later as an
    unexplained 404."""
    ref = (issue or "").strip().lstrip("#").strip()
    bare = bool(ref) and len(ref) <= _ISSUE_MAX and bool(_ISSUE_RE.match(ref))
    qualified = bool(ref) and len(ref) <= _QUALIFIED_MAX and bool(_QUALIFIED_RE.match(ref))
    if not (bare or qualified):
        return "", ("that is not a ticket reference — letters, digits, '-' or '_', optionally "
                    "with the repository it lives in "
                    f"(e.g. 189, #189, CONT-412, owner/name#189), got {issue!r}")
    return ref, ""
