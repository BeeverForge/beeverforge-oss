"""What a forge can do for the factory beyond the port, declared by its adapter (#1299).

THE GAP. The platform grew on one hosted forge. What it learned to do there since came as optional
methods that one adapter has and the others do not, and the core fell through when one was missing:
nothing failed in a test, and a project on another forge found out when a card stopped for a person.

So each adapter DECLARES what it can do, as `capabilities`, a set of the names below. The core asks
through `asked`, which reads the declaration and not the object: a method nobody declared is not
called, and a declared one that is missing is a contract test's failure. `beeverforge doctor` prints
what a project's forge cannot do, and what happens there instead.

EVERY ENTRY SAYS WHAT HAPPENS WITHOUT IT (`instead`), because "not supported" tells a person at a
stopped card nothing. `cannot` is that sentence, for the doctor and for the stop.

AN ADAPTER THAT DECLARES NOTHING, an add-on written before this, is read as it was: by the methods
it has. The doctor then says the table is read off its methods.

WHAT IS NOT HERE. An attribute that describes a forge (`checks_are_typed`, `closing_keyword`,
`description_limit`) is not something it can do, and `unread_checks` speaks of a credential.

PURE: no forge is named here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Capability:
    """`what` completes "the factory cannot …"; `instead` is what happens there; `methods` are the
    adapter's, all of which a forge that declares the capability has."""

    what: str
    instead: str
    methods: tuple[str, ...]


CAPABILITIES: dict[str, Capability] = {
    "merge_gates": Capability(
        "list the checks a branch requires before a pull request is open",
        "a check that only a person can settle is first met by a card",
        ("merge_gates",)),
    "named_check": Capability(
        "merge a change on the pass of the check `merge_verified_by` names",
        "a change whose review could not verify it waits for a person",
        ("pr_head_check",)),
    "pinned_merge": Capability(
        "merge a change only at the commit that was checked",
        "the merge the watch would make is not made, and the card waits for a person",
        ("mergeable_state_at", "pr_head_sha", "force_merge_pinned")),
    "check_findings": Capability(
        "read what a failing check reported",
        "a failing one stops the card for a person, who reads it on the forge",
        ("check_findings_why",)),
    "check_reasons": Capability(
        "read why a check failed, or that it never started",
        "the check is named with its link, and a person reads the reason on the forge",
        ("check_reasons",)),
    "rerun_failed": Capability(
        "run a failed build again",
        "an agent is sent to repair it, and a person runs it again on the forge when no change to "
        "the code settles it",
        ("rerun_failed",)),
    "rerun_check": Capability(
        "run a review check again",
        "a person runs it again on the forge",
        ("rerun_check",)),
    "review_comments": Capability(
        "read the review comments on a pull request",
        "a person says what to change with `adjust`",
        ("review_comments",)),
    "answer_threads": Capability(
        "reply to a review thread or resolve it",
        "where every conversation must be resolved before a merge, a person resolves them",
        ("reply_to_thread", "resolve_thread")),
    "pr_ended_by": Capability(
        "read who merged or closed a pull request",
        "the card says that it ended and names nobody",
        ("pr_ended_by",)),
    "pr_history": Capability(
        "show a pull request's reviews and why its merge was refused on the panel",
        "the pull request's own page on the forge shows them",
        ("pr_events", "pr_refusal")),
    "claims": Capability(
        "claim a card so that no other deployment starts it",
        "`shared_board` is refused, and one deployment works the board",
        ("claim", "claim_holder")),
    "release_claims": Capability(
        "release the claim a stopped job left on a card",
        "a person deletes the claim on the forge",
        ("unclaim", "claims_held")),
    "changed_files": Capability(
        "list the files a pull request changed",
        "a delivery is announced without them",
        ("changed_files",)),
    "file_link": Capability(
        "link to a file as it is at one commit",
        "a delivered document is named without a link",
        ("file_link",)),
    "deploy_history": Capability(
        "read the runs of a deployment pipeline, or why one failed",
        "only the run of the merge commit itself is watched, and a failure is told without its log",
        ("deploy_runs", "contains", "deploy_failure")),
    "run_contents": Capability(
        "list what a pipeline run published",
        "a criterion that waits for a published artefact is left for a person to confirm",
        ("run_artefacts", "artefact_files")),
    "test_run": Capability(
        "read how each test of a pipeline run came out",
        "the evidence of a card's tests is asked of a person",
        ("test_run",)),
    "change_requests": Capability(
        "list a repository's merged pull requests for the published delivery record",
        "that part of the record says it is not available",
        ("merged_change_requests",)),
    "releases": Capability(
        "list a repository's releases for the published delivery record",
        "that part of the record says it is not available",
        ("cut_releases",)),
    "create_repository": Capability(
        "create a repository",
        "a person creates the context repository and names it",
        ("create_repository",)),
    "branch_protection": Capability(
        "read what protects a branch",
        "`beeverforge certify` reports it as unknown, which is not a pass",
        ("branch_protection",)),
    "credential_permissions": Capability(
        "read what its own credential is granted",
        "`beeverforge certify` reports it as unknown, which is not a pass",
        ("credential_permissions",)),
    "published_releases": Capability(
        "list the published releases of the platform",
        "`beeverforge certify` reports the newest release as unknown",
        ("published_releases",)),
}

_OF_METHOD = {m: name for name, c in CAPABILITIES.items() for m in c.methods}


def declared(forge: object) -> frozenset[str] | None:
    """The names `forge`'s adapter declares, or None when it declares none. Read off the type, and
    only a set of names counts: a `MagicMock` answers every attribute, and is not a declaration."""
    said = getattr(type(forge), "capabilities", None)
    if not isinstance(said, frozenset) or not all(isinstance(n, str) for n in said):
        return None
    return said


def undeclared(forge: object, method: str) -> bool:
    """Whether `forge`'s adapter declares what it can do and left out the capability `method` is
    part of. False for an adapter that declares nothing, and for a method of no capability."""
    names, of = declared(forge), _OF_METHOD.get(method)
    return names is not None and of is not None and of not in names


def asked(forge: object, method: str) -> Callable | None:
    """`forge`'s `method`, when its adapter declares the capability it is part of, else None: the
    one way the core reaches an optional act. An adapter with no declaration is read by the
    methods it has."""
    names = declared(forge)
    if names is not None and _OF_METHOD[method] not in names:
        return None
    found = getattr(forge, method, None)
    return found if callable(found) else None


def can(forge: object, name: str) -> bool:
    """Whether `forge` offers the capability `name`, whole."""
    return all(asked(forge, m) is not None for m in CAPABILITIES[name].methods)


def missing(forge: object) -> list[str]:
    """The capabilities `forge` does not offer, in the table's order."""
    return [name for name in CAPABILITIES if not can(forge, name)]


def cannot(forge: object, name: str, *, instead: bool = True) -> str:
    """The sentence for a person: what the factory cannot do on this forge and, with `instead`,
    what happens there."""
    from beeverforge import plugins

    entry = CAPABILITIES[name]
    return (f"on {plugins.display_name(forge, 'this forge')} the factory cannot {entry.what}"
            + (f": {entry.instead}" if instead else ""))
