"""The project's merge policy, asked for a merge the Tech Lead's session wants to make (#1294).

ONE POLICY FOR BOTH ROADS. The factory's own merge asks `orchestrator/merge_policy.py` while the
change is in its hands; a session decides later, from outside the box, so here the same function is
asked with what the job says it last read of the change. Asked twice: by the tool, which has to say
why not, and by the job that is told to merge, which takes nobody's word for it.

A POLICY THAT COULD NOT BE READ HOLDS: what it would have left to a person is not known."""

from __future__ import annotations

import logging

from beeverforge.contracts.run import MergeHold, RunResult

log = logging.getLogger("beeverforge.runtime")


def repository_of(project, ticket_id: str, pr_url: str = "") -> str:
    """THE REPOSITORY THE CHANGE GOES INTO when it is not the project's own: the policy, the
    protected paths and the checks that hold a merge are that repository's manifest's. "" for the
    project's own. ASKED OF THE ONE FUNCTION THAT KNOWS IT ON EVERY BOARD (`card_repo._ref_repo`,
    the platform's own included), never read off the reference alone; it RAISES when the board
    could not say, and a card whose repository cannot be named is a person's merge."""
    from beeverforge.runtime.card_repo import _is_default_repo, _ref_repo

    if pr_url:
        # THE PULL REQUEST'S OWN ADDRESS says the repository when a reference does not (a number)
        try:
            from beeverforge.adapters.forge.base import repository_of_change
            from beeverforge.adapters.forge.registry import build_forge

            found = repository_of_change(build_forge(project), pr_url)
        except Exception as exc:  # noqa: BLE001 — the reference is asked next
            log.info("the address %s did not name a repository (%s)", pr_url, str(exc)[:120])
            found = ""
        if found:
            return "" if _is_default_repo(project, found) else found
    repo, _ = _ref_repo(project, str(ticket_id or ""))
    return "" if not repo or _is_default_repo(project, repo) else repo


def what_holds(project, result: RunResult, *, after_a_pass: bool,
               manifest=None) -> MergeHold | None:
    """What `project`'s policy leaves to a person of the change `result` describes, or None. After a
    pass, what the reading of the new head did not measure holds too. `manifest` is the project's,
    when the caller has just read it."""
    from beeverforge.orchestrator import merge_policy
    from beeverforge.policy.profiles import resolve_profile
    from beeverforge.techlead import sight

    try:
        repo = repository_of(project, result.ticket_id, result.pr_url or "")  # raises: unread
        manifest = manifest or (sight._manifest_of(project, repo) if repo
                                else sight._manifest_of(project))
        profile = resolve_profile(manifest.profile)
        return merge_policy.hold_of(manifest, result, profile=profile) or (
            merge_policy.what_a_reading_after_a_pass_leaves_out(manifest, result)
            if after_a_pass else None)
    except Exception as exc:  # noqa: BLE001 — said, and nothing is merged on it
        log.warning("BEEVERFORGE_MERGE_POLICY_UNREAD project=%s (%s): the merge is left to a "
                    "person", getattr(project, "name", "?"), str(exc)[:200])
        return MergeHold(kind="policy-unread")
