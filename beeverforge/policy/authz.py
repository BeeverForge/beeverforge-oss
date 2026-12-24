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
    ROLE_AREAS,
    ROLES,
    SCOPES,
    roles_from_group,
    satisfies,
)

log = logging.getLogger("beeverforge.policy")
PROD_APPROVERS_ENV = "BEEVERFORGE_PROD_APPROVERS"
APPROVERS_ENV = "BEEVERFORGE_APPROVERS"


@dataclass(frozen=True)
class Decision:
    """Whether they may, and why — because a refusal a person cannot act on is a dead end.

    The reason is for a LOG and for a sentence, never for a client to branch on: the front ends
    map `allowed`, and prose that becomes a protocol is prose nobody can improve."""

    allowed: bool
    why: str = ""
    #: True when the answer could not be decided because a grant source could not be read — a
    #: broken deployment, not a credential that lacks the role: the action answers UNAVAILABLE.
    unavailable: bool = False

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
    if any(str(a) in names for a in (getattr(project, "admins", None) or ())):
        roles.add(OPERATOR)
    cfg = getattr(project, "product", None)
    if any(str(a) in names for a in (getattr(cfg, "admins", None) or ())):
        roles.add(PRODUCT_OWNER)
    by_role = getattr(project, "roles", None)
    if isinstance(by_role, dict):
        for role, holders in by_role.items():
            if role in ROLES and any(str(h) in names for h in (holders or ())):
                roles.add(role)
    return roles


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


def _approver_store_problem(subject: Subject, env=None) -> str:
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


def roles_of(subject: Subject | None, project=None, *, env=None) -> frozenset[str]:
    """Every role `subject` holds here; never raises, an empty set means nobody."""
    if subject is None:
        return frozenset()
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
                    "granting nothing from it", type(exc).__name__)
    return frozenset(roles & set(ROLES))


def _product_off(project) -> bool:
    if project is None:
        return False
    cfg = getattr(project, "product", None)
    return cfg is not None and not getattr(cfg, "enabled", True)


def _who(subject: Subject | None) -> str:
    if subject is None:
        return "this credential"
    return str(getattr(subject, "id", "") or getattr(subject, "display", "") or "this credential")


def _denied_role(subject, role: str, name: str) -> Decision:
    if role == APPROVER:
        return Decision(
            False,
            f"{_who(subject)} is not an approver of this project — {name} requires the approver "
            f"role; the approver name and password that were sent were not used; ask whoever owns "
            f"the host to grant the approver role")
    who = _who(subject)
    held = f"{who} does not hold the {role} role that {name} requires"
    if subject is None or not getattr(subject, "known", False):
        held = f"{who} holds no role here — {name} needs the {role} role"
    return Decision(False, f"{held} — ask somebody who holds the {role} role")


def may(subject: Subject, *, action=None, project=None, scope: str | None = None,
        on=None, env=None) -> Decision:
    if action is not None:
        role = str(getattr(action, "role", "") or "")
        wanted = str(getattr(action, "scope", "") or FLOOR)
        if wanted not in SCOPES:
            log.error("BEEVERFORGE_AUTHZ_UNKNOWN_SCOPE %r — refusing; known scopes are "
                      "%s", wanted, sorted(SCOPES))
            return Decision(False, f"unknown authorization scope {wanted!r}")
        if role not in ROLES:
            log.error("BEEVERFORGE_AUTHZ_UNKNOWN_ROLE %r on %s — refusing; known roles are %s",
                      role, getattr(action, "name", "?"), ROLES)
            return Decision(False, f"unknown authorization role {role!r}")
        if wanted == PRODUCT and _product_off(project):
            return Decision(False, "the product role is not enabled on this project")
        held = roles_of(subject, project, env=env)
        if any(satisfies(h, role) and wanted in ROLE_AREAS.get(h, ()) for h in held):
            return Decision(True)
        if role == APPROVER:
            problem = _approver_store_problem(subject, env)
            if problem:
                log.error("BEEVERFORGE_APPROVER_STORE_UNREADABLE the approver role could not be "
                          "decided — %s", problem)
                return Decision(False, f"the approver role could not be read from the legacy "
                                       f"approver store — {problem}", unavailable=True)
        return _denied_role(subject, role, str(getattr(action, "name", "this action")))
    wanted = FLOOR if scope is None else scope
    if wanted not in SCOPES:
        log.error("BEEVERFORGE_AUTHZ_UNKNOWN_SCOPE %r — refusing; known scopes are "
                  "%s", wanted, sorted(SCOPES))
        return Decision(False, f"unknown authorization scope {wanted!r}")
    if wanted == PRODUCT and _product_off(project):
        return Decision(False, "the product role is not enabled on this project")
    held = roles_of(subject, project, env=env)
    needed = PRODUCT_OWNER if wanted == PRODUCT else OPERATOR
    if any(satisfies(role, needed) and wanted in ROLE_AREAS.get(role, ()) for role in held):
        return Decision(True)
    if not held and (subject is None or not getattr(subject, "known", False)):
        return Decision(False, "the deployment could not tell who is asking")
    who = str(getattr(subject, "id", "") or "this credential")
    return Decision(False, f"{who} is not on this project's {wanted} allowlist")


def is_admin(subject: Subject, project, *, scope: str | None = None, env=None) -> bool:
    return bool(may(subject, project=project, scope=FLOOR if scope is None else scope, env=env))
