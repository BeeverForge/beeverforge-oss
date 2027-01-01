"""May this person do this — decided once, in the Core (C-26, #55).

AUTHORIZATION LIVING IN THE TRANSPORT PRODUCES ONE AUTHORIZATION MODEL PER TRANSPORT. There were
three, and they did not know about each other:

    Slack   `project.admins`          an allowlist per project; empty = read-only for everyone
    product `project.product.admins`  a second allowlist, for the gestures that WRITE
    panel   `BEEVERFORGE_PANEL_TOKEN`        a shared password — everyone holding it was the same
    person

The failure is not that the three rules differ; two of them differing is legitimate, because the
tech-lead's floor and the client's requirements are different things to be trusted with. The
failure is that the rules lived where the requests arrive, so answering "who may do this" meant
reading three front ends, and adding a fourth surface meant inventing a fourth answer.

WHAT MOVED AND WHAT DID NOT. The DECISION moved here. The DATA did not: the allowlists still live
on the project, because who may act on a project is that project's business and always was. This
module is where the two allowlists are read and the same question is answered the same way for
every door.

IDENTITY ANSWERS *WHO*, THIS ANSWERS *MAY THEY*, and the split is load-bearing. An identity
provider that could also grant permission would be a provider that can promote its own callers —
which is exactly what "the panel token means admin" was.

EMPTY MEANS NOBODY, everywhere. It is the safe default and it is also the honest one: a deployment
that has not said who may act has not said it, and guessing "then everyone" is how a factory ends
up acting on the word of whoever found the URL.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from beeverforge.identity.base import Subject
from beeverforge.policy.vocabulary import (
    APPROVER,
    FLOOR,
    OPERATOR,
    PRODUCT,
    PRODUCT_OWNER,
    REQUESTER,
    ROLE_AREAS,
    ROLES,
    SCOPES,
    roles_from_group,
    satisfies,
)

log = logging.getLogger("beeverforge.policy")
PROD_APPROVERS_ENV = "BEEVERFORGE_PROD_APPROVERS"
APPROVERS_ENV = "BEEVERFORGE_APPROVERS"
#: The least role that reads the audit (`GET /api/v1/audit`, ADR-0057 D3): the trail says who was
#: allowed and refused what across the deployment, so reading the floor is not enough.
AUDIT_READER = OPERATOR


@dataclass(frozen=True)
class Decision:
    """Whether they may, and why — because a refusal a person cannot act on is a dead end.

    The reason is for a LOG and for a sentence, never for a client to branch on: the front ends
    map `allowed`, and prose that becomes a protocol is prose nobody can improve."""

    allowed: bool
    why: str = ""
    #: A grant source could not be read, so the answer is `unavailable` (a 503 on the panel) and
    #: never "you are nobody" (ADR-0057 D1).
    unavailable: bool = False
    #: The product module's own refusal word, when the row would have refused with one.
    refusal: str = ""

    def __bool__(self) -> bool:
        return self.allowed


def __getattr__(name: str):
    if name == "FACTORY":
        log.warning("BEEVERFORGE_AUTHZ_SCOPE_RENAMED `factory` is now `floor`; the old name is "
                    "read for one release")
        return FLOOR
    raise AttributeError(name)


def _names(subject: Subject) -> set[str]:
    # AN ANONYMOUS SUBJECT HAS NO NAME TO MATCH a project's `admins`, `product.admins` or `roles:`
    # entry or the host's approver list (ADR-0057 D1): its groups scope the credential, they do not
    # grant it a role by name, or a shared product token would become a product-owner wherever a
    # project lists the group `product`.
    if not getattr(subject, "known", bool(getattr(subject, "id", ""))):
        return set()
    names = {str(getattr(subject, "id", "") or ""),
             *(str(g) for g in (getattr(subject, "groups", ()) or ()))}
    names.discard("")
    return names


def _project_roles(project, subject: Subject) -> set[str]:
    roles: set[str] = set()
    names = _names(subject)
    if not names:
        return roles
    admins = getattr(project, "admins", None)
    if admins is not None and not isinstance(admins, (list, tuple, set, frozenset)):
        raise TypeError("project.admins is not a list")
    if any(str(a) in names for a in (admins or ())):
        roles.add(OPERATOR)
    cfg = getattr(project, "product", None)
    product_admins = getattr(cfg, "admins", None) if cfg is not None else None
    if product_admins is not None and not isinstance(product_admins,
                                                    (list, tuple, set, frozenset)):
        raise TypeError("product.admins is not a list")
    if any(str(a) in names for a in (product_admins or ())):
        roles.add(PRODUCT_OWNER)
    by_role = getattr(project, "roles", None)
    if by_role is not None and not isinstance(by_role, dict):
        raise TypeError("project.roles is not a mapping")
    if isinstance(by_role, dict):
        for role, holders in by_role.items():
            if holders is not None and not isinstance(holders, (list, tuple, set, frozenset)):
                raise TypeError("project.roles holders are not a list")
            if role in ROLES and any(str(h) in names for h in (holders or ())):
                roles.add(role)
    return roles


#: The floor rows a product admin may also run on their own product where the project says so
#: (#489). The rest of what operating a product takes is already the product area's: queueing,
#: reordering, closing, correcting and sending a stopped card back are `product_*` rows.
PRODUCT_OPERATOR_ROWS = frozenset({"resume", "skip", "card_edit"})


def operates(subject: Subject | None, project) -> bool:
    """Whether `subject` operates this project's factory by being its product admin (#489): the
    project says so (`product_admins_operate`), its product role is on, and the subject is named
    there. By the project's own lists only — a deployment-wide role is nobody's "own product".
    A grant that cannot be read is no."""
    if (subject is None or project is None or _product_off(project)
            or getattr(project, "product_admins_operate", False) is not True):
        return False
    try:
        return PRODUCT_OWNER in _project_roles(project, subject)
    except Exception as exc:  # noqa: BLE001 — the policy never raises
        log.warning("BEEVERFORGE_AUTHZ_GRANTS_UNREAD a grant source could not be read (%s); "
                    "the product's admins do not operate it", type(exc).__name__)
        return False


def operator_grants_unread(subject: Subject | None, project, *, env=None) -> str:
    """Why `operates` could not be answered, or "": a grant source that could not be read, on a
    project that lets its product admins operate it, is `unavailable` and never "no" (ADR-0057
    D1)."""
    if getattr(project, "product_admins_operate", False) is not True:
        return ""
    return roles_and_problem(subject, project, env=env)[1]


def _host_approver_roles(subject: Subject, env=None) -> set[str]:
    names = _names(subject)
    if not names:
        return set()
    roles: set[str] = set()
    source = env if env is not None else {}
    raw = str(source.get(PROD_APPROVERS_ENV, "") or "")
    if any(name.strip() in names for name in raw.split(",") if name.strip()):
        roles.add(APPROVER)
    if env is None:
        return roles  # the transports hand the environment in; without it the host grants nothing
    from beeverforge import approvals

    try:
        stored = approvals.source(env)
    except Exception as exc:  # noqa: BLE001 — the policy never raises
        log.error("BEEVERFORGE_APPROVER_STORE_UNREADABLE the legacy approver store could not be "
                  "read (%s); granting no approver role from it", type(exc).__name__)
        return roles
    if stored.problem:
        log.error("BEEVERFORGE_APPROVER_STORE_UNREADABLE %s", stored.unreadable)
    if stored.malformed:
        log.warning("BEEVERFORGE_APPROVER_ENTRY_UNUSABLE %s", stored.unusable)
    # AN ENTRY IS A PERSON'S LOGIN, never a group: a directory chooses its own group names
    if str(getattr(subject, "id", "") or "") in stored.logins:
        roles.add(APPROVER)
    return roles


def approver_store_problem(subject: Subject | None, env=None) -> str:
    """Why the legacy approver store cannot say whether `subject` holds the role; empty when it
    can. The entries of that store are the people holding the approver role for this release."""
    if env is None:
        return ""
    from beeverforge import approvals

    try:
        stored = approvals.source(env)
    except Exception as exc:  # noqa: BLE001 — the policy never raises
        return f"the legacy approver store could not be read ({type(exc).__name__})"
    if stored.problem:
        return stored.unreadable
    if _names(subject) and str(getattr(subject, "id", "") or "") in stored.malformed:
        return stored.unusable
    return ""


def roles_and_problem(subject: Subject | None, project=None,
                      *, env=None) -> tuple[frozenset[str], str]:
    """`(roles, why_unread)` — every role this subject holds here, and the sentence when a grant
    source could not be read. A read that answers "who may" refuses the whole answer on a non-empty
    `why_unread`, never a partial set (ADR-0057 D1)."""
    if subject is None:
        return frozenset(), ""
    roles: set[str] = set(getattr(subject, "roles", ()) or ())
    # A GROUP'S NAME GRANTS ONLY THE TWO AREA WORDS. A directory chooses its own group names, so one
    # called `approver` or `admin` is nobody's grant: a role arrives in `subject.roles`, set by the
    # provider from host configuration or its group map (ADR-0057 D3)
    for group in tuple(getattr(subject, "groups", ()) or ()):
        if str(group).strip() in SCOPES:
            roles.update(roles_from_group(group))
    try:
        if project is not None:
            roles.update(_project_roles(project, subject))
        roles.update(_host_approver_roles(subject, env))
    except Exception as exc:  # noqa: BLE001
        log.warning("BEEVERFORGE_AUTHZ_GRANTS_UNREAD a grant source could not be read (%s); "
                    "refusing with unavailable", type(exc).__name__)
        return frozenset(roles & set(ROLES)), (
            "the policy could not read the grant source "
            f"({type(exc).__name__}) — try again when the store answers")
    return frozenset(roles & set(ROLES)), ""


def roles_of(subject: Subject | None, project=None, *, env=None) -> frozenset[str]:
    """Every role `subject` holds here; never raises, an empty set means nobody."""
    return roles_and_problem(subject, project, env=env)[0]


def _product_off(project) -> bool:
    if project is None:
        return False
    cfg = getattr(project, "product", None)
    return cfg is not None and not getattr(cfg, "enabled", True)


def _who(subject: Subject | None) -> str:
    if subject is None:
        return "this credential"
    return str(getattr(subject, "id", "") or getattr(subject, "display", "") or "this credential")


def _approvers_unread(problem: str) -> Decision:
    log.error("BEEVERFORGE_APPROVER_STORE_UNREADABLE the approver role could not be decided — %s",
              problem)
    return Decision(False, f"the approver role could not be read from the legacy approver store — "
                           f"{problem}", unavailable=True)


def _denied_role(subject, role: str, name: str) -> Decision:
    if role == APPROVER:
        return Decision(
            False,
            f"{_who(subject)} is not an approver of this project — {name} requires the approver "
            f"role; the approver name and password that were sent were not used; ask whoever owns "
            f"the host to grant the approver role")
    who = _who(subject)
    if role == PRODUCT_OWNER:
        return Decision(False, f"{who} is not a product admin of this project — {name} requires "
                               f"the product-owner role; ask somebody who holds it")
    held = f"{who} does not hold the {role} role that {name} requires"
    if subject is None or not getattr(subject, "known", False):
        held = f"{who} holds no role here — {name} needs the {role} role"
    return Decision(False, f"{held} — ask somebody who holds the {role} role")


def may_read_audit(subject: Subject | None, held) -> Decision:
    """Whether `held`, the roles a credential holds deployment-wide, reads the audit."""
    if any(satisfies(role, AUDIT_READER) for role in held):
        return Decision(True)
    return _denied_role(subject, AUDIT_READER, "the audit read")


#: The card rows that a card's own requester may do on their own card (#1174, ADR-0057 D3). A
#: product owner may do them on any card, and a vouched operator may too; any other requester only
#: on the card they asked for.
_REQUESTER_CARD_ROWS = frozenset({"product_adjust", "product_accept_change",
                                  "product_withdraw_card"})
_VOUCHED_ROWS = frozenset({"product_resume_parked"})


def _vouched(held: set[str] | frozenset[str]) -> bool:
    """A subject that holds operator and may enter product (ADR-0057 D3): an admin, or an operator
    who is also a requester."""
    return (any(satisfies(role, OPERATOR) for role in held)
            and PRODUCT in ROLE_AREAS_of(held))


def ROLE_AREAS_of(held) -> frozenset[str]:
    areas: set[str] = set()
    for role in held:
        areas.update(ROLE_AREAS.get(role, ()))
    return frozenset(areas)


def _is_requester(subject, requester: str) -> bool:
    return bool(requester) and bool(getattr(subject, "id", "")) and \
        str(getattr(subject, "id", "")) == str(requester)


def _card_not_yours(project, name: str, ref: str) -> tuple[str, str]:
    """The product module's own "not yours" sentence for a card row, so the refusal a person
    reads from the admission is the one the row would have said (#1174)."""
    try:
        from beeverforge.product import voice
        from beeverforge.product.module import approvers_of

        language = getattr(project, "language", None)
        approvers = approvers_of(project) if project is not None else []
        if name == "product_adjust":
            return voice.adjust_said("not_yours", ref=ref, language=language,
                                     approvers=approvers), "not_yours"
        if name == "product_accept_change":
            return voice.accept_change_said("not_yours", ref=ref, language=language,
                                            approvers=approvers), "not_yours"
        if name == "product_withdraw_card":
            return voice.card_withdrawn_result(ref=ref, how="not_yours", language=language,
                                               approvers=approvers), "not_yours"
    except Exception as exc:  # noqa: BLE001 — a refusal sentence is never allowed to raise
        log.info("could not compose the product refusal for %s (%s)", name, type(exc).__name__)
    return f"this card is not yours to act on with {name}", "not_yours"


def may(subject: Subject, *, action=None, project=None, scope: str | None = None,
        on=None, env=None) -> Decision:
    if action is not None:
        role = str(getattr(action, "role", "") or "")
        wanted = str(getattr(action, "scope", "") or FLOOR)
        name = str(getattr(action, "name", "this action") or "this action")
        if wanted not in SCOPES:
            log.error("BEEVERFORGE_AUTHZ_UNKNOWN_SCOPE %r — refusing; known scopes are "
                      "%s", wanted, sorted(SCOPES))
            return Decision(False, f"unknown authorization scope {wanted!r}")
        if role not in ROLES:
            log.error("BEEVERFORGE_AUTHZ_UNKNOWN_ROLE %r on %s — refusing; known roles are %s",
                      role, name, ROLES)
            return Decision(False, f"unknown authorization role {role!r}")
        if wanted == PRODUCT and _product_off(project):
            return Decision(False, "the product role is not enabled on this project")
        held, problem = roles_and_problem(subject, project, env=env)
        if problem:
            return Decision(False, problem, unavailable=True)
        if name in PRODUCT_OPERATOR_ROWS and operates(subject, project):
            return Decision(True)
        vouched = _vouched(held)
        owner = any(satisfies(h, PRODUCT_OWNER) for h in held)
        carded = isinstance(on, dict) and "requester" in on
        if name in _VOUCHED_ROWS and vouched:
            return Decision(True)
        if getattr(action, "per_card", False) and carded:
            requester = str(on.get("requester") or "")
            mine = _is_requester(subject, requester)
            if name in _REQUESTER_CARD_ROWS:
                if owner or vouched or mine:
                    return Decision(True)
                why, word = _card_not_yours(project, name, str(on.get("ref") or ""))
                return Decision(False, why, refusal=word)
            if name == "product_correct_card":
                if owner or vouched or mine:
                    return Decision(True)
                return _denied_role(subject, PRODUCT_OWNER, name)
            if name == "product_release":
                # the row's own test (`_product_release`): the requester role, where any is granted
                asks = not held or any(satisfies(h, REQUESTER) for h in held)
                if owner or (mine and asks
                             and getattr(project, "release_by_requester", False) is True):
                    return Decision(True)
                return _denied_role(subject, PRODUCT_OWNER, name)
        if getattr(action, "per_param", "") and isinstance(on, dict) and "conversation" in on:
            conversation = str(on.get("conversation") or "")
            if conversation:
                from beeverforge.product.conversation import is_room

                # the caller's own unsent draft needs the row's role, in the room too
                if is_room(conversation) and not on.get("own_draft"):
                    if owner:
                        return Decision(True)
                    return Decision(
                        False,
                        f"{_who(subject)} is not a product owner — {name} in the project's room "
                        f"needs the {PRODUCT_OWNER} role")
        # NOBODY APPROVES WHILE THE LIST OF APPROVERS CANNOT BE READ, not even who holds the role
        # by a group or by the host's configuration: it is not known who may
        if role == APPROVER and (problem := approver_store_problem(None, env)):
            return _approvers_unread(problem)
        if any(satisfies(h, role) and wanted in ROLE_AREAS.get(h, ()) for h in held):
            return Decision(True)
        # …while one entry that is not a hash costs only its own login
        if role == APPROVER and (problem := approver_store_problem(subject, env)):
            return _approvers_unread(problem)
        if name in ("product_promote", "product_reorder") and project is not None:
            try:
                from beeverforge.product.module import unauthorized_message

                return Decision(False, unauthorized_message(project), refusal="not_yours")
            except Exception as exc:  # noqa: BLE001 — the generic role refusal stands
                log.info("could not compose the product refusal for %s (%s)", name,
                         type(exc).__name__)
        return _denied_role(subject, role, name)
    wanted = FLOOR if scope is None else scope
    if wanted not in SCOPES:
        log.error("BEEVERFORGE_AUTHZ_UNKNOWN_SCOPE %r — refusing; known scopes are "
                  "%s", wanted, sorted(SCOPES))
        return Decision(False, f"unknown authorization scope {wanted!r}")
    if wanted == PRODUCT and _product_off(project):
        return Decision(False, "the product role is not enabled on this project")
    held, problem = roles_and_problem(subject, project, env=env)
    if problem:
        return Decision(False, problem, unavailable=True)
    needed = PRODUCT_OWNER if wanted == PRODUCT else OPERATOR
    if any(satisfies(role, needed) and wanted in ROLE_AREAS.get(role, ()) for role in held):
        return Decision(True)
    if not held and (subject is None or not getattr(subject, "known", False)):
        return Decision(False, "the deployment could not tell who is asking")
    who = str(getattr(subject, "id", "") or "this credential")
    return Decision(False, f"{who} is not on this project's {wanted} allowlist")


def is_admin(subject: Subject, project, *, scope: str | None = None, env=None) -> bool:
    return bool(may(subject, project=project, scope=FLOOR if scope is None else scope, env=env))
