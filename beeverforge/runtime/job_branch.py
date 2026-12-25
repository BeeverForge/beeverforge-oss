"""Which prefix a card's job branch carries (#742): decided ONCE, where a job starts, and kept.

A deployment may name its job branches `feature/<card>` instead of `beeverforge/<card>`
(`namespace.JOB_BRANCH_PREFIX_ENV`). The name is recalculated from the card on every entry, so two
readings of that setting in the life of one job would be two branches: the repair of an open pull
request would push to one nobody watches. So the setting is read here, by the door that starts the
job, and what it said travels with the job (`JobParams.branch_prefix`) to each pass of it, the
remote box's included. No pass reads the environment, and neither does the workflow.

A CARD WHOSE PULL REQUEST IS OPEN KEEPS THE PREFIX IT WAS OPENED UNDER, also when a new job of it
starts after the setting changed: the card's record says which branch that was (`BRANCH`, written
with `pr_opened`), and the forge whether it is still open.
"""

from __future__ import annotations

import logging

from beeverforge import namespace

log = logging.getLogger("beeverforge.job_branch")

#: The fact of a card's `pr_opened` transition that names the branch the pull request is from.
BRANCH = "branch"


class PullRequestUnread(RuntimeError):
    """Whether the card has a pull request open under the prefix used before could not be read.
    The job is not started: under the new prefix it would build the card a second time."""


def recorded_prefix(project, card: str) -> str:
    """The prefix of the branch `card`'s newest pull request was opened from, as its record says,
    or "" when it says none: no pull request, one from before the record kept it (which had the
    product's own), or a record that could not be read (said in the log by its reader)."""
    from beeverforge.runtime import endings

    if project is None:
        return ""
    repo, bare = _named(project, card)
    # the project's own card may be spelled with its repository or without, and the record is
    # kept under the spelling its job had
    for spelled in dict.fromkeys((card, *(() if repo else (bare,)))):
        try:
            history = endings.history_of(project, spelled)
        except Exception as exc:  # noqa: BLE001 — a record that cannot be read is not an empty one
            log.warning("the record of %s %s could not be read (%s): its job takes the prefix "
                        "the deployment sets, as a card whose record says none does",
                        getattr(project, "name", "?"), spelled, str(exc)[:160])
            return ""
        for row in reversed(getattr(history, "rows", ()) or ()):
            if str(getattr(row, "event", "") or "") != "pr_opened":
                continue
            facts = row.facts or {}
            branch = str(facts.get(BRANCH) or "")
            if not branch and "job_state" not in facts:
                continue
            prefix, slash, _ = branch.partition("/")
            return prefix if slash else ""
    return ""


def for_a_new_job(project, card: str, *, forge=None) -> str:
    """The prefix a job of `card` starting now works under, as its params carry it: "" for the
    product's own, so a deployment that sets nothing starts its jobs exactly as it did.

    Raises `namespace.BadJobBranchPrefix` for a setting that is no prefix, and `PullRequestUnread`
    when the setting differs from what the card used before and the forge could not say whether
    that pull request is open. The forge is asked in no other case."""
    wanted = namespace.job_branch_prefix()
    before = recorded_prefix(project, card) or namespace.BRANCH_PREFIX
    chosen = before if before != wanted and _is_open(project, card, before, forge) else wanted
    return "" if chosen == namespace.BRANCH_PREFIX else chosen


def _is_open(project, card: str, prefix: str, forge) -> bool:
    repo, bare = _where(project, card)
    branch = namespace.job_branch(bare, prefix=prefix)
    try:
        forge = forge or _forge_of(project)
        url = forge.pr_for_head(branch, **repo)
        state = str(forge.pr_status(pr=url, **repo) or "").strip().lower() if url else ""
    except Exception as exc:  # noqa: BLE001 — a read that raised is a read that failed
        url, state = None, str(exc)[:160]
    if url is None or (url and not state):
        raise PullRequestUnread(
            f"whether `{branch}` has an open pull request could not be read from the forge"
            f"{f' ({state})' if state else ''}, and {namespace.JOB_BRANCH_PREFIX_ENV} now names "
            f"another prefix, so #{str(card).lstrip('#')} is not started: it could be built a "
            f"second time beside that pull request. Start it again once the forge answers.")
    if state == "open":
        log.info("BEEVERFORGE_JOB_BRANCH_KEPT project=%s card=%s: its pull request is open from "
                 "`%s`, so its job goes on there", getattr(project, "name", "?"), card, branch)
        return True
    return False


def pull_request_of(project, card: str, forge, *, repo: str | None = None, branch_id: str = ""
                    ) -> tuple[str | None, str]:
    """`(url, branch)` of the pull request `card`'s job opened, for whoever reads the card and not
    its job. The answer is `ForgeAdapter.pr_for_head`'s: "" when there is none, None when the forge
    could not say. A card of another repository is asked about in that one (C-18); `repo`, when
    given, is where to ask, for a reader that always names it, and `branch_id` what names the
    branch there (`card_repo.branch_id`), for one that knows it.

    Asked under the prefix the card's record names, then the configured one, then the product's
    own, and the first pull request found answers: one read, as ever, where nothing is
    configured."""
    if repo is not None:
        where, bare = {"repo": repo}, branch_id or str(card).rpartition("#")[2]
    else:
        where, bare = _where(project, card)
    branches = [namespace.job_branch(bare, prefix=p) for p in _prefixes(project, card)]
    unread = False
    for branch in branches:
        url = forge.pr_for_head(branch, **where)
        if url:
            return url, branch
        unread = unread or url is None
    return (None if unread else ""), branches[0]


def open_change_of(project, card: str) -> str:
    """The pull request a job of `card` opened that the forge says is still open, else "". The
    forge is asked only when the card's record says one was opened. NEVER RAISES: one that cannot
    be read is "", and the card is judged as any other."""
    from beeverforge.runtime import endings

    try:
        history = endings.history_of(project, card)
        if not endings.opened_a_change(history):
            return ""
        forge = _forge_of(project)
        url, _branch = pull_request_of(project, card, forge)
        if url and str(forge.pr_status(pr=url) or "") == "open":
            return url
    except Exception as exc:  # noqa: BLE001 — not known is not open
        log.info("whether %s %s has an open pull request could not be read (%s)",
                 getattr(project, "name", "?"), card, str(exc)[:160])
    return ""


def change_still_open(project, card: str) -> str | None:
    """`open_change_of` for a caller that may not take "not known" for "none" (#1609): the pull
    request of `card`'s branch that is still open, `""` for none, None when it could not be read.
    The forge is asked whatever the card's record says, which may not have been readable."""
    try:
        forge = _forge_of(project)
        url, _branch = pull_request_of(project, card, forge)
        if not url:
            return url
        return url if str(forge.pr_status(pr=url) or "") == "open" else ""
    except Exception as exc:  # noqa: BLE001 — not known, said
        log.info("whether %s %s has an open pull request could not be read (%s)",
                 getattr(project, "name", "?"), card, str(exc)[:160])
        return None


def _prefixes(project, card: str) -> list[str]:
    try:
        configured = namespace.job_branch_prefix()
    except namespace.BadJobBranchPrefix:  # no job starts on it, and `doctor` says so
        configured = namespace.BRANCH_PREFIX
    known = (recorded_prefix(project, card), configured, namespace.BRANCH_PREFIX)
    return list(dict.fromkeys(p for p in known if p))


def prefix_of(project, card: str) -> str:
    """The prefix a branch of `card` is looked for under first: the one its record names, else the
    configured one, else the product's own."""
    return _prefixes(project, card)[0]


def _named(project, card: str) -> tuple[dict[str, str], str]:
    """The repository `card`'s own ref names, only where it is not the project's own, and the
    card's number in it (C-18)."""
    from beeverforge.contracts.refs import split_repo_ref
    from beeverforge.runtime.card_repo import runs_elsewhere

    repo, bare = split_repo_ref(card)
    return ({"repo": repo} if repo and runs_elsewhere(project, repo) else {}), bare


def _where(project, card: str) -> tuple[dict[str, str], str]:
    """Where the forge is asked about `card`, and what names its branch there: a board whose refs
    cannot say a card's repository keeps it beside the card (`card_repo.branch_id`, #1288)."""
    from beeverforge.contracts.refs import split_repo_ref
    from beeverforge.runtime.card_repo import asked_of_its_repository, branch_id

    if project is None or split_repo_ref(card)[0]:
        return _named(project, card)
    return asked_of_its_repository(project, card), branch_id(project, card)


def _forge_of(project):
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.credentials import deployment_forge_token, forge_token_for

    return build_forge(project, token=forge_token_for(project) or deployment_forge_token(project))
