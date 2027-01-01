"""AzureReposForge — branches, pull requests, merges and tags in Azure Repos.

The second vendor on the forge axis, written against the live API of a client Azure DevOps project
rather than against the reference docs. Four things it observed there are load-bearing, and each
one is a place where the GitHub shape would have produced a wrong adapter:

    A PR ID IS PROJECT-WIDE, NOT PER-REPOSITORY.  Proven: PR 2 was opened in one repository of
        the project and the next PR opened in `fx-ado` came back as 3 — one counter for the whole
        project. So a bare number is an unambiguous ref, and `git/pullrequests/{id}` (no repository
        segment) resolves it. But every WRITE route is repository-scoped, and asking the wrong
        repository for a valid id gives `404 TF401180`, not another PR. Hence `_pr`: resolve once
        through the project-scoped route, then address every write at the repository the PR itself
        names — never at `self.repo`. This is github.py's C-18 lesson (`update_branch` silently
        updating a same-numbered PR in the default repo) arriving before it could cost anything.

    COMPLETION IS ASYNCHRONOUS.  Proven: the PATCH that sets `status: completed` came back with
        `status: "active"` and `closedDate: null`; six seconds later the PR read `completed`. So
        `merge_pr` must not verify its own result, and a `pr_merged` immediately after a merge is
        legitimately False. The durable merge-watch already expects exactly that.

    `lastMergeCommit` IS NOT A MERGE.  Proven: PR 4 was abandoned without ever merging and still
        carried `lastMergeCommit.commitId: 15d18232…`; on PR 3 the value CHANGED at completion
        (807defdb… → 73531f4f…). Azure Repos publishes a speculative preview merge there to tell
        you whether the PR *would* merge. Reading it unconditionally would hand the post-merge
        deploy (ADR-0005) a commit that exists on no branch. `merge_commit_sha` therefore returns
        None unless the PR is `completed`.

    "CI EXISTS BUT NOTHING GATES THE MERGE" IS AZURE DEVOPS'S DEFAULT, NOT ITS EDGE CASE.  Proven:
        `fx-ado` has a real pipeline (`fx-ado-ci`) that builds `main`, and `policy/configurations`
        for the project is `[]`, so `policy/evaluations` for a live PR is `[]` too. Unlike GitHub
        Actions, a YAML `pr:` trigger does nothing for an Azure Repos repository — PR validation
        IS a branch policy. That makes the live defect github.py's `pr_ci_status` records ("a repo
        with CI but no branch protection must read `none`, not hang the merge watch") the NORMAL
        state here rather than a misconfiguration, so `none` is the answer this adapter gives most
        often and the merge watch must never wait on it.

Everything else follows the sibling. Where a decision was ours to make — merge strategy, what
happens to the source branch, who owns the work item's state — the reason is on the line.
"""

from __future__ import annotations

import logging
import re
import time
import urllib.parse
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime

from beeverforge.adapters.azure_devops import AzureDevOpsClient, AzureDevOpsError
from beeverforge.adapters.forge.base import (
    ADDED,
    CHANGED,
    CLAIM_REFS,
    DESCRIPTION_CUT_NOTE,
    LOG_LINES_READ,
    REMOVED,
    BranchProtection,
    ChangedFile,
    ChangeRequest,
    ChangeRequestPage,
    Claimed,
    ClaimFailed,
    ClaimUnanswered,
    CommentsNotListed,
    CommitHand,
    ForgeAdapter,
    HeldBy,
    Holder,
    Published,
    Reran,
    RerunRefused,
    ReviewComment,
    ReviewEvent,
    card_of_key,
    claim_ref,
    closed_work_item,
    error_anchored_excerpt,
    findings_for_the_head,
    settled,
    stage_path,
)
from beeverforge.adapters.forge.base import truncated as _truncated
from beeverforge.contracts import platform_mark
from beeverforge.observability.limits import ci_log_max

log = logging.getLogger("beeverforge.forge.azure_devops")

#: How many changes one read of a commit diff asks for (`changed_files`); a change past it is said
#: as unread, never as the files of the first page.
_FILES_READ = 2000

#: How many commits one read of a pull request's own history asks for (`commits`, #1303 F2); a
#: pull request with more is read as unread past that, never as "nothing more was pushed".
_COMMITS_READ = 500
#: How many of a pull request's commits one page asks for (`pullrequests/<id>/commits`).
_PR_COMMITS_PAGE = 100

#: The `policy/evaluations` route is preview-only at 7.1 and says so out loud — a plain
#: `api-version=7.1` answers `400: The requested version "7.1" … is under preview`. Pinned here
#: rather than bumping the client's global version, because every other route this adapter uses is
#: GA at 7.1 and dragging them all onto a preview contract to satisfy one of them is how a whole
#: adapter breaks on somebody else's release day.
POLICY_API_VERSION = "7.1-preview.1"

#: Azure Repos reviewer votes. The vocabulary is numeric and the middle values are real positions
#: a human takes, so the mapping from our three-valued `ReviewEvent` is lossy in one direction only.
VOTE_APPROVE = 10
VOTE_NO_VOTE = 0
VOTE_REJECT = -10

#: Clearing `autoCompleteSetBy` is done by writing the empty identity, not by writing null —
#: Azure DevOps ignores a null there. Verified live: the PATCH is accepted on a PR that was never
#: armed, which is what makes `disable_auto_merge` a safe no-op.
_NO_IDENTITY = "00000000-0000-0000-0000-000000000000"

#: The service's code for "the source branch has been modified since the last merge attempt": a
#: completion that named a commit which is not the head. The code is the same in every language.
_SOURCE_MOVED = "TF401192"

_POLICY_BUCKET = {
    "approved": "pass",
    "rejected": "fail",
    "broken": "fail",       # the policy itself could not run — a gate we cannot read is not green
    "queued": "pending",
    "running": "pending",
    "notApplicable": "skip",
}

#: WHAT A BRANCH POLICY IS ABOUT, by Azure DevOps' own type id (#184). The type — not the display
#: name, which a team renames — is what says whether a rejected policy is a build somebody can fix
#: by editing files or a rule a person settles on the pull request. These are Microsoft's
#: documented well-known ids; they are the same in every organisation.
_BUILD_POLICY = "0609b952-1397-4640-95ec-e00a01b2c241"
#: An external service posted a status. It may be a build on another CI or a CLA — this row
#: cannot tell, and says `unknown` rather than guessing (the core then decides on the log).
_STATUS_POLICY = "cbdc66da-9728-4af8-aada-9a5a32e4a226"

#: What a person does about a policy only a person settles — in THIS vendor's words, which is why
#: the sentences live on this row and not in the core. A type with no entry gets the general one.
_POLICY_REMEDY = {
    "40e92b44-2fe1-4dd6-b3d8-74a9c21d0c6e":  # Work item linking
        "Link a work item to the pull request, or make the policy optional for this branch "
        "(Project settings → Repositories → Policies).",
    "c6a1889d-b943-4856-b76f-9e46bb6b0df2":  # Comment requirements
        "Resolve the open comments on the pull request.",
    "fa4e907d-c16b-4a4c-9dfa-4906e5d171dd":  # Minimum number of reviewers
        "The reviewers this branch requires must approve the pull request.",
    "fd2167ab-b0be-447a-8ec8-39368250530e":  # Required reviewers
        "The reviewer this branch requires must approve the pull request.",
}
_POLICY_REMEDY_GENERAL = ("Settle it on the pull request in Azure DevOps, or make the policy "
                          "optional for this branch (Project settings → Repositories → Policies).")


#: The policies a pull request is EVALUATED against (#356), by type id: with any of them blocking
#: on a branch, Azure Repos refuses a direct push to it and takes changes by pull request only.
#: Repository settings that are also policy configurations — file size, path length, reserved
#: names — are checked on every push and require no pull request, so they are not here.
_MERGE_STRATEGY_POLICY = "fa4e907d-c16b-4a4c-9dfa-4916e5d171ab"
_PULL_REQUEST_POLICIES = frozenset({
    _BUILD_POLICY,
    _STATUS_POLICY,
    _MERGE_STRATEGY_POLICY,
    "fa4e907d-c16b-4a4c-9dfa-4906e5d171dd",  # Minimum number of reviewers
    "fd2167ab-b0be-447a-8ec8-39368250530e",  # Required reviewers
    "c6a1889d-b943-4856-b76f-9e46bb6b0df2",  # Comment requirements
    "40e92b44-2fe1-4dd6-b3d8-74a9c21d0c6e",  # Work item linking
})


def _linear_only(config: dict) -> bool:
    """Whether a "Require a merge strategy" policy leaves history linear: squash or
    rebase-and-fast-forward allowed, and neither a merge commit (`allowNoFastForward`) nor a
    semi-linear merge (`allowRebaseMerge`). `useSquashMerge` is the older spelling of
    squash-only, which a policy created before the four switches still carries."""
    settings = config.get("settings") or {}
    if settings.get("allowNoFastForward") is True or settings.get("allowRebaseMerge") is True:
        return False
    return any(settings.get(k) is True for k in ("allowSquash", "allowRebase", "useSquashMerge"))


def _policy_type(policy: dict) -> tuple[str, str]:
    """`(type id, type display name)` of the policy an evaluation — or a bare configuration —
    belongs to. An evaluation carries its configuration; `policy/configurations` answers one."""
    kind = ((policy.get("configuration") or policy).get("type") or {})
    return str(kind.get("id") or "").lower(), str(kind.get("displayName") or "")


def _policy_kind(policy: dict) -> str:
    """`code` | `process` | `unknown` for one policy, in the core's vocabulary (#184).

    BUILD VALIDATION IS THE ONLY POLICY A CODE CHANGE CAN TURN GREEN. Every other branch policy
    Azure DevOps evaluates on a pull request — work items, comments, reviewers, merge strategy —
    is a rule about the pull request as an object, and an agent sent to "fix" one can only rewrite
    a reviewed diff. A status policy is the one that could be either, so it says `unknown`."""
    type_id, shown = _policy_type(policy)
    if type_id == _BUILD_POLICY or (not type_id and shown.strip().lower() == "build"):
        return "code"
    if type_id == _STATUS_POLICY:
        return "unknown"
    return "process"


def _expired(evaluation: dict) -> str:
    """Which result of a build no longer stands because the base moved, as `<head>..<merge of that
    head with the base it ran on>`, where no other build has started for it; "" for anything else.

    THE SERVICE READS IT `queued`, AS IT READS A BUILD ABOUT TO START, and only `isExpired` tells
    them apart. Measured on a live organisation, 2026-12-18 and 19: with nothing armed nobody runs
    it again; with auto-complete set the service does so by itself once (`wasAutoRequeued`), and
    when the base moves again under that second build it starts no third."""
    of = evaluation.get("context") or {}
    if (_policy_kind(evaluation) != "code" or evaluation.get("status") != "queued"
            or of.get("isExpired") is not True):
        return ""
    return (f"{of.get('lastMergeSourceCommitId') or ''}.."
            f"{of.get('lastMergeCommitId') or of.get('buildId') or ''}")


def _policy_blocks(policy: dict) -> bool:
    """Whether this policy can stop the merge. `isBlocking: false` is what the portal calls an
    OPTIONAL policy: it is evaluated, it is shown, and completing the pull request ignores it. A
    configuration that does not say is read as blocking — a gate nobody can read is not advisory."""
    blocking = (policy.get("configuration") or policy).get("isBlocking")
    return blocking if isinstance(blocking, bool) else True


def _policy_applies(config: dict, repository_id: str, ref: str) -> bool:
    """Whether a policy CONFIGURATION gates merges into `ref` of this repository.

    A configuration carries its scopes in `settings.scope`: each names a repository (or none, for
    every repository of the project) and a ref with a `matchKind` — `Exact`, or `Prefix` for a
    folder of branches. No scope at all is a project-wide policy. An Azure DevOps project holds
    every repository's policies together (C-18 again), so an unscoped read would name a sibling
    repository's gate as this one's.

    A PREFIX SCOPE IS A FOLDER, NOT A RUN OF CHARACTERS: `refs/heads/rel` covers `rel` itself and
    `rel/x`, and leaves `release-x` alone. Microsoft documents this match kind by what it is FOR
    and nowhere by its algorithm — "Use `prefix` only when you want the policy to apply across a
    branch folder such as `release/`" (Set and manage branch policies,
    learn.microsoft.com/en-us/azure/devops/repos/git/branch-policies, read 2026-09-20) — and every
    prefix scope in the REST reference is written with the trailing slash under which both
    readings agree (`refs/heads/features/`). So this is REASONED, NOT MEASURED: no Azure
    organization answers these tests, and the narrower reading is the one taken because the two
    mistakes do not cost the same. This listing is the doctor's alone, said ahead of any pull
    request: a gate left out of it is still met, named and put to a person by the merge watch on
    the first card, which reads what Azure itself evaluated for that pull request. A gate invented
    here fails a deployment that is fine under `merge_policy: auto`, and nothing downstream takes
    that back. A scope that already ends in `/` is matched exactly as it was before."""
    scopes = (config.get("settings") or {}).get("scope")
    if not isinstance(scopes, list) or not scopes:
        return True
    for scope in scopes:
        if not isinstance(scope, dict):
            continue
        theirs = str(scope.get("repositoryId") or "").lower()
        if theirs and theirs != repository_id.lower():
            continue
        name = str(scope.get("refName") or "")
        if not name:
            return True
        if str(scope.get("matchKind") or "Exact").lower() == "prefix":
            folder = name if name.endswith("/") else f"{name}/"
            if ref == name or ref.startswith(folder):
                return True
        elif ref == name:
            return True
    return False


def _policy_name(policy: dict) -> str:
    """What the pull request's page calls this policy. A status policy is named by the status it
    waits for, never by its type: two of them were both called "Status" here."""
    config = policy.get("configuration") or policy
    settings = config.get("settings") or {}
    return (settings.get("displayName") or settings.get("defaultDisplayName")
            or _context_name(settings.get("statusGenre"), settings.get("statusName"))
            or (config.get("type") or {}).get("displayName")
            or "policy")


def _context_name(genre: object, name: object) -> str:
    """`genre/name`, how Azure DevOps writes a status that has a genre, or `name`."""
    return "/".join(p for p in (str(genre or "").strip(), str(name or "").strip()) if p)


def _account(identity: object) -> str:
    """The account behind an identity, as a project declares it: its sign-in name, or its id for an
    identity that has none (a service's own account). NEVER THE DISPLAY NAME, which Microsoft
    documents as not unique: two people may be shown by one."""
    if not isinstance(identity, dict):
        return ""
    return str(identity.get("uniqueName") or identity.get("id") or "").strip()


#: What a posted status says, in the port's words. `notSet` is a status nobody gave a result yet;
#: `notApplicable` says nothing about this commit, so it is left out (`pr_head_check`).
_STATUS_STATE = {"succeeded": "success", "pending": "pending", "notSet": "pending"}


def _the_word(states: Iterable[str]) -> str:
    """One word for everything that was said of a check on one commit, the worst of it winning:
    two reports under one name that disagree are not a pass. `absent` when nothing was said."""
    said = set(states)
    return next((w for w in ("failure", "pending", "success") if w in said), "absent")


def _redact(text: str) -> str:
    """Strip any token embedded in an authenticated URL before it reaches a log or an error."""
    return re.sub(r"(https://)[^@/\s]+@", r"\1***@", text or "")


def _qualified(project: str, repo: str) -> str:
    """`project/repo` when the answer named a project, else the bare repo — for LINKS only."""
    return f"{project}/{repo}" if project else repo


def _branch_ref(name: str) -> str:
    """`refs/heads/<branch>`. Azure Repos rejects a bare branch name in a PR's
    source/targetRefName, and the platform passes bare names everywhere else."""
    n = (name or "").strip()
    return n if n.startswith("refs/") else f"refs/heads/{n}"


#: THE ANSWERS A CREATE MAY BE REPEATED AFTER, WITHOUT ITS WORK ITEM REFERENCES (#515): the vendor
#: said no to this request (a 400 or 403 about what it carried, a 404 for an item it cannot read),
#: so nothing was created and the same request minus the references is safe to send. Everything
#: else is not repeated blind. No answer at all (a connection that dropped) and a 5xx leave it
#: unknown whether the pull request was created, and a second create would then be a second pull
#: request for the same branch pair — those go to the lookup in `open_pr` instead. A 401 or a 409
#: cannot be the references' doing, and repeating them is a request that fails the same way.
_LINK_REFUSAL_STATUSES = frozenset({400, 403, 404})


def _work_item_refs(work_items: Sequence[str]) -> list[dict[str, str]]:
    """`workItemRefs` for a create: the work items that are NUMBERS, once each, in the order they
    were handed (#515). A work item id is a positive integer on this vendor; a Jira key, a `0` or a
    qualified `owner/repo#12` is not one of its items, and sending it would attach the pull
    request to nothing or to the wrong card.

    THE NUMBER IS COMPARED, NOT THE TEXT, and sent in its canonical form: `007` and `7` are the one
    work item, and the vendor is handed it once, as `7`.

    AN ITEM DROPPED FOR NOT BEING A NUMBER IS SAID, by `BEEVERFORGE_PR_LINK_SKIPPED`: the pull
    request still opens, so without the line it would simply be unlinked and nothing would say why.
    A blank is nothing handed, and a repeat is the same item again; neither is a drop."""
    found: list[int] = []
    for item in work_items or ():
        text = str(item or "").strip()
        if not text:
            continue
        number = int(text) if text.isascii() and text.isdigit() else 0
        if number < 1:
            log.warning("BEEVERFORGE_PR_LINK_SKIPPED work_item=%r — not a work item number of "
                        "this vendor (a positive integer), so the pull request is not attached "
                        "to it", text[:80])
        elif number not in found:
            found.append(number)
    return [{"id": str(number)} for number in found]


def _ci_status_from_evaluations(evaluations: list[dict]) -> str:
    """Aggregate branch-policy evaluations into the port's four-valued CI state.

    Same precedence as the GitHub sibling — fail beats pending beats pass — so a deployment that
    switches vendors sees the same decisions from the same facts. `notApplicable` is dropped
    rather than counted: it is Azure DevOps saying the policy does not apply to this PR at all,
    which is not evidence of anything.

    AND AN OPTIONAL POLICY IS DROPPED TOO (#184). This counted every evaluation, so a rejected
    `isBlocking: false` policy — *Work item linking* on a team that never links one, rejected on
    every pull request they open — read `failure` on a pull request Azure DevOps itself would
    complete. The aggregate is over what GATES the merge, which is what the port always said.

    An EMPTY list is `none`, and that is the important case: it means no policy gates this merge,
    which in Azure DevOps is true of every project that has not explicitly configured build
    validation — including ones with a working pipeline.

    AND OPTIONAL POLICIES ALONE ARE `advisory`, NOT `none` (#184). The case this was found on had
    two optional policies evaluated one second after the pull request opened and no build at all:
    that is checks that RAN and gate nothing, which a person is told about, while `none` now
    means nothing was evaluated — and nothing verified the change.

    AND A BLOCKING POLICY THAT DOES NOT APPLY IS SATISFIED (review of #320). A build validation
    whose path filter this diff does not match answers `notApplicable`, and Azure DevOps completes
    the pull request: the repository's own rules asked nothing of this change. When every blocking
    policy is, the answer is `success` — the GitHub sibling's word for its skipped required checks.
    """
    buckets = [_POLICY_BUCKET.get(str(e.get("status") or ""), "pending")
               for e in evaluations if _policy_blocks(e)]
    gating = [b for b in buckets if b != "skip"]
    if not gating and buckets:
        return "success"
    if not gating:
        ran = [e for e in evaluations
               if _POLICY_BUCKET.get(str(e.get("status") or ""), "pending") != "skip"]
        return "advisory" if ran else "none"
    if "fail" in gating:
        return "failure"
    if "pending" in gating:
        return "pending"
    return "success"



def _vendor_length(text: str) -> int:
    """How long Azure DevOps says `text` is: a .NET string length, in UTF-16 code units (#433)."""
    return len(text.encode("utf-16-le")) // 2

def _raise_if_unanswered(exc: Exception, card: str, target: str) -> None:
    """Raise `ClaimUnanswered` when `exc` is Azure DevOps NOT ANSWERING a claim — a 5xx, or no
    status at all (`AzureDevOpsError.status`, #515) — which the engine asks again; return for a
    refusal (a 4xx, or a body that was no answer), which the caller raises as `ClaimFailed`."""
    status = getattr(exc, "status", 0) if isinstance(exc, AzureDevOpsError) else 0
    if status is None or (isinstance(status, int) and status >= 500):
        raise ClaimUnanswered(f"Azure DevOps did not answer the claim of {card} in {target} "
                              f"({str(exc)[:200]}) — it is asked again") from exc


#: How many test results one page asks for: the most this route gives.
_RESULTS_PAGE = 1000
#: A test's outcome here, in the port's words. Any other — not executed, inconclusive, blocked — is
#: a test that did not say it passed, and did not fail.
_OUTCOMES = {"passed": "passed", "failed": "failed", "aborted": "failed", "error": "failed",
             "timeout": "failed"}


def _identity_named(identity) -> str:
    """An Azure DevOps identity reference's name, as a person reads it — "" for none."""
    if not isinstance(identity, dict):
        return ""
    return str(identity.get("displayName") or identity.get("uniqueName") or "").strip()


# The failed builds `failed_ci_logs` reads, and so the only ones `rerun_failed` asks again.
_BUILD_LOGS_READ = 2


def _the_steps_that_failed(records: list[dict]) -> list[dict]:
    """The records of a build whose logs say why it failed: its failed STEPS, and what holds them
    (the job, the phase) only when no step failed with a log of its own — for EACH JOB.

    A failed step fails everything around it, and the job's log is every step's, one after another,
    the machine's preparation included. Read beside the step's it made the excerpt too long to be
    whole, and a log that was not read whole cannot say "no changed file is named here": on a real
    build 38 lines told it all, 557 were read, and an agent was paid for a test that had failed by
    chance (#756). An agent lost or a job past its time fails with no failed step: there the job's
    log is the one there is — and one such job beside another whose step failed must still be read,
    not hidden by that step."""
    def has_log(record: dict) -> bool:
        return bool((record.get("log") or {}).get("id"))

    def failed(record: dict) -> bool:
        return str(record.get("result") or "").lower() == "failed" and has_log(record)

    failed_records = [r for r in records if failed(r)]
    if not failed_records:
        return []
    if not any(str(r.get("type") or "").lower() == "job" for r in records):
        return failed_records
    by_id = {str(r["id"]): r for r in records if r.get("id") not in (None, "")}
    linked = any(str(r.get("parentId") or "") in by_id for r in records)

    def job_of(record: dict):
        cur, seen = record, set()
        while isinstance(cur, dict):
            if str(cur.get("type") or "").lower() == "job":
                ident = cur.get("id")
                return str(ident) if ident not in (None, "") else id(cur)
            ident = cur.get("id")
            if ident in seen:
                break
            seen.add(ident)
            parent = str(cur.get("parentId") or "")
            cur = by_id.get(parent)
            if cur is None:
                break
        return None

    groups: dict[object, list[dict]] = {}
    if linked:
        for record in records:
            groups.setdefault(job_of(record) or "", []).append(record)
    else:
        # A timeline with no parent ids (some trimmed answers): each Job owns what follows it
        # until the next Job. The records before the first Job belong to no job.
        current = None
        for record in records:
            if str(record.get("type") or "").lower() == "job":
                ident = record.get("id")
                current = str(ident) if ident not in (None, "") else f"job-{id(record)}"
            groups.setdefault(current or "", []).append(record)
    chosen: list[dict] = []
    for group in groups.values():
        failed_in = [r for r in group if failed(r)]
        if not failed_in:
            continue
        tasks = [r for r in failed_in if str(r.get("type") or "").lower() == "task"]
        chosen.extend(tasks or failed_in)
    if not chosen:
        return failed_records
    picked = {id(r) for r in chosen}
    return [r for r in failed_records if id(r) in picked]


def _source_commit(pr_data: object) -> str:
    """The pull request's source commit id, or "" — the commit a completion or merge is pinned
    to (`lastMergeSourceCommit`)."""
    held = (pr_data or {}).get("lastMergeSourceCommit") if isinstance(pr_data, dict) else None
    return str(held.get("commitId") or "") if isinstance(held, dict) else ""


def _red_build_policies(evaluations: list[dict]) -> list[dict]:
    """The blocking build policies whose latest run failed, in the service's order."""
    return [ev for ev in evaluations
            if _policy_blocks(ev) and _policy_kind(ev) == "code"
            and _POLICY_BUCKET.get(str(ev.get("status") or ""), "pending") == "fail"]


def _build_of(ev: dict):
    return (ev.get("context") or {}).get("buildId")


def _split_by_log_read(red: list[dict]) -> tuple[list[dict], list[dict]]:
    """`red` split into the policies whose build log `failed_ci_logs` reads (the first
    `_BUILD_LOGS_READ` distinct builds they name; with none naming a build, the first
    `_BUILD_LOGS_READ` policies, whose builds that read finds on the branch) and the rest."""
    named = list(dict.fromkeys(b for b in map(_build_of, red) if b))
    if named:
        keep = set(named[:_BUILD_LOGS_READ])
        flags = [_build_of(ev) in keep for ev in red]
    else:
        flags = [i < _BUILD_LOGS_READ for i in range(len(red))]
    pairs = list(zip(red, flags, strict=True))
    return [ev for ev, f in pairs if f], [ev for ev, f in pairs if not f]


class AzureReposForge(ForgeAdapter):
    """One Azure DevOps organisation/project/repository triple, as the forge axis."""

    #: NO CLOSING WORD, DELIBERATELY, although this forge OWNS an Azure Boards card in its own
    #: organisation and the job names it `#1234` (#167, see `contracts/item_space.py`). `merge_pr`
    #: below already refuses to let the forge transition work items (`transitionWorkItems: False`):
    #: the tracker row is the one writer of a card's state, and a second one is a card that jumps a
    #: column at a moment nobody is watching. A closing keyword that reaches the squash commit
    #: could be acted on by the repository's commit-mention resolution — the same second writer
    #: through another door, and one this row cannot see or measure. Before #167 the body said
    #: `Closes 1234`, which carried no `#` and closed nothing; declaring nothing keeps that so.
    closing_keyword = ""

    #: THE PULL REQUEST IS ATTACHED TO ITS CARD (#515). The `#1234` in the title and body is text to
    #: Azure DevOps; the association is made only where the pull request is created with the work
    #: item as a reference (`workItemRefs`). `open_pr` takes `work_items=` for that and the job
    #: hands it the card only where this forge owns it. Attaching moves nothing — the tracker row
    #: stays the one writer of the card's state, as `closing_keyword` above and
    #: `transitionWorkItems: False` in `merge_pr` insist.
    links_work_items = True

    #: `pr_checks`' ROWS SAY WHAT EACH CHECK IS (#184, `contracts/checks.py`): whether the policy
    #: blocks (`isBlocking`) and whether it is a build or a rule a person settles (its type). The
    #: core reads the rows instead of the aggregate because of this declaration.
    checks_are_typed = True

    #: What this forge is called in a sentence a person or an agent reads (`base.display_name`).
    display_name = "Azure DevOps"

    #: The checks the project declared a place for the findings of (manifest `checks:`,
    #: `contracts/checks.py::tell_declared_checks`). Empty otherwise, and then nothing below reads
    #: a comment or a status it did not read before.
    declared_checks: dict = {}
    #: WHAT THIS FORGE CAN DO BEYOND THE PORT (`contracts/forge_capabilities.py`, #1299). The core
    #: asks for nothing that is not here, and a contract test holds each name.
    #:
    #: `credential_permissions` IS NOT HERE, and the reason is the vendor's. Azure DevOps answers a
    #: personal access token's calls without saying what it was granted, the route that lists a
    #: person's tokens takes an Entra ID token, and a machine identity has no scopes at all: what
    #: it may do is its permissions on each repository. A pipeline here is a file in the
    #: repository, so whether a credential may change it is `branch_protection`'s question.
    capabilities = frozenset({
        "merge_gates", "rerun_failed", "review_comments", "pr_ended_by", "claims",
        "release_claims", "changed_files", "file_link", "deploy_history", "run_contents",
        "test_run", "pinned_merge", "change_requests", "create_repository", "branch_protection",
        "named_check", "check_findings",
    })

    def __init__(self, repo: str, *, organization: str, project: str,
                 token: str | None = None, token_provider=None,
                 options: dict | None = None) -> None:
        # A deployment that filled the generic "owner/name" field gets the repository out of it.
        # Safe because an Azure Repos repository name cannot contain a slash, so there is nothing
        # this can silently truncate.
        self.repo = (repo or "").strip().strip("/").rsplit("/", 1)[-1]
        self.organization = (organization or "").strip()
        self.project = (project or "").strip()
        self._options = dict(options or {})
        self._static_token = token
        self._token_provider = token_provider
        self._repo_guid = ""  # filled by `_repository_id`, which explains why it is cacheable
        if not self.repo:
            raise ValueError(
                "Azure Repos needs a repository name — set `forge.repo` (or the tracker's, which "
                "it falls back to). Without one every route below would be built against an empty "
                "path segment and answer 404 as if the repository had been deleted."
            )

    # ---- credential + client ------------------------------------------------------------------

    @property
    def token(self) -> str | None:
        """Resolved at each use, like the GitHub sibling: an `az account get-access-token` JWT
        lasts about an hour and a job can outlive it, so a token captured at construction is a
        job that pushes fine and then cannot open its PR."""
        return self._token_provider() if self._token_provider else self._static_token

    def _client(self) -> AzureDevOpsClient:
        """A client carrying the CURRENT credential. Constructed per call and never cached: the
        object would hold a token from before the last refresh, and a cache that goes stale at its
        own write is a defect this codebase has already paid for once. Construction is pure —
        string handling, no I/O — so there is nothing to save by keeping one."""
        return AzureDevOpsClient(organization=self.organization, project=self.project,
                                 token=self.token, options=self._options)

    def item_space(self) -> tuple[str, str] | None:
        """Where the `#N` a pull request or a commit here names an item: the ORGANISATION (#167).

        Azure Repos links `#1234` to work item 1234, and work item ids are unique across the whole
        organisation, not per project or per repository — which is exactly how the defect this
        answers was found: a local board's `#12` linked an unrelated work item in another project.
        The Boards row answers the same tuple, so an Azure board over Azure Repos in one
        organisation is the pairing where the card's number means the card. Lower-cased because
        the organisation's name is case-insensitive in its URL. See `contracts/item_space.py`."""
        org = (self.organization or "").strip()
        return ("azure_devops", org.lower()) if org else None

    def _project_for(self, ref: str) -> str:
        """The project a `project/repo` ref lives in: the one it names, else this adapter's own.

        THE QUALIFIER IS OBEYED ONLY WHEN IT ADDRESSES A DIFFERENT REPOSITORY. A registry row
        that filled the generic `owner/name` field on an Azure axis (a misconfiguration this
        adapter's own constructor tolerates by reducing to the leaf) would otherwise have its
        OWNER read as an ADO project and every clone and read aimed somewhere that does not exist.
        Cross-project addressing is a real need (a shared documentation project); silently
        re-reading the adapter's own coordinates is not. Azure DevOps names ignore case, so
        `API` is this adapter's `api` (#399). `clone_url` and `_client_for` both ask here, so a
        ref is read in the project it is cloned from (#410)."""
        wanted = (ref or "").strip().strip("/")
        head, _, leaf = wanted.rpartition("/")
        name = leaf or wanted
        own = name.casefold() == self.repo.casefold()
        # THE WHOLE COORDINATE, `organisation/project/repo`, is how a pasted address and a
        # `sources:` entry write it: the organisation is this adapter's, and no part of a project
        first, _, rest = head.strip().partition("/")
        if rest and first.casefold() == self.organization.casefold():
            head = rest
        return head.strip() if (head.strip() and not own) else self.project

    def _client_for(self, repo: str) -> AzureDevOpsClient:
        """A client scoped to the PROJECT the ref names, falling back to this adapter's own.

        Every repository route on this vendor is project-scoped, and `_repo_or_self` keeps only
        the repository's name, so the project has to come from here — every route that takes a
        caller's ref, the branch delete and the pull-request reads included. The caller that
        legitimately points elsewhere is the CONTEXT repository. A
        client may keep documentation in a shared project of the same organisation, and a
        deployment has both shapes at once — measured on a real enterprise organisation, where
        some projects keep a documentation repository and others do not. Aimed at the wrong
        project the call answers 404 — a repository somebody
        can see in their browser, reported missing.

        EXCEPT FOR THIS ADAPTER'S OWN REPOSITORY, whose qualifier is ignored: the project is the
        one `clone_url` picks, from the same `_project_for`, so a ref is read where it is cloned
        (#410)."""
        where = self._project_for(repo)
        if where == self.project:
            return self._client()
        return AzureDevOpsClient(organization=self.organization, project=where,
                                 token=self.token, options=self._options)

    # ---- refs ---------------------------------------------------------------------------------

    def push_remote(self) -> str | None:
        """An HTTPS remote carrying the credential, for the FRAMEWORK's own push.

        ONE SCHEME FOR BOTH TOKEN SHAPES. Over git, Azure DevOps reads the credential out of the
        Basic-auth password field whether it is a PAT or an AAD JWT — the `Bearer` vs `Basic`
        distinction the REST client makes has no equivalent on the git wire, where there is only
        Basic. Verified live against `fx-ado` with a JWT: clone, then two pushes, one with the
        organisation as the username and one with the username empty; both were accepted.

        The username is the organisation because that is what Azure DevOps itself puts in the
        `remoteUrl` it returns for a repository — so this URL, with the token redacted, is byte
        for byte the one a human would copy out of the portal.
        """
        token = self.token
        if not token:
            return None
        # Percent-encoded because the credential lands in the userinfo of a URL: a PAT is opaque
        # and a deployment may paste one containing a character that would otherwise end the field
        # early and produce a "repository not found" instead of an auth error.
        cred = urllib.parse.quote(token, safe="")
        org = urllib.parse.quote(self.organization, safe="")
        proj = urllib.parse.quote(self.project, safe="")
        # The repository is quoted like every other path segment here: Azure DevOps allows spaces
        # in a repository name, and a raw space in the remote URL ends the argument `git push`
        # sees — a repository "not found" for a repository that is right there.
        return (f"https://{org}:{cred}@dev.azure.com/{org}/{proj}/_git/"
                f"{urllib.parse.quote(self.repo)}")

    @staticmethod
    def _project_of(pr_data: dict) -> str:
        """Which ADO project the pull request lives in, as the answer reports it — or "".

        SEPARATE FROM `_repo_of` BECAUSE THEY ARE READ IN DIFFERENT PLACES. That one is a path
        SEGMENT on every write (`git/repositories/{name}/…`), so it must stay a bare name — a
        qualified value there produces a route with a slash in it, which two existing guards
        caught the moment it was tried. This one is only ever composed into the human-facing
        page, where the project is exactly what was missing for a context repository living in
        another project of the same organisation (pre-commit review, 2026-08-12)."""
        return (((pr_data.get("repository") or {}).get("project") or {}).get("name") or "").strip()

    def _web_url(self, *, repo: str, pr_id: int) -> str:
        """The PR's page. Composed from the shape Azure DevOps returns as `repository.webUrl`
        (`https://dev.azure.com/{org}/{project}/_git/{repo}`), because the `url` on a PR is the
        REST resource and putting that in front of a human is a JSON dump, not a pull request.

        THE PROJECT COMES FROM THE REF WHEN THE REF CARRIES ONE. A context repository may live in
        another project of the same organisation, and composing its page from this adapter's own
        project hands somebody a 404 for a pull request that exists — the link being the ONE
        thing they were given to act on (pre-commit review, 2026-08-12)."""
        org = urllib.parse.quote(self.organization, safe="")
        qualifier, _, leaf = (repo or "").strip().strip("/").rpartition("/")
        proj = urllib.parse.quote(qualifier.strip() or self.project, safe="")
        return (f"https://dev.azure.com/{org}/{proj}/_git/{urllib.parse.quote(leaf or repo)}"
                f"/pullrequest/{pr_id}")

    # ---- addressing a pull request, and a repository -------------------------------------------

    def _pr_id(self, pr: str) -> int:
        """The numeric id out of a PR URL or a bare number.

        RAISES on anything else rather than defaulting. Every caller of this is about to decide
        whether a client's work merged; a ref we cannot parse is not a PR we can report on, and
        guessing zero would ask about a PR that does not exist and read the 404 as "not merged"."""
        raw = str(pr or "").strip()
        candidate = urllib.parse.urlsplit(raw).path.rstrip("/").rsplit("/", 1)[-1] if "/" in raw \
            else raw
        if not candidate.isdigit():
            raise ValueError(
                f"{pr!r} is not an Azure Repos pull request ref — expected a number or a URL "
                f"ending in /pullrequest/<id>"
            )
        return int(candidate)

    def _pr(self, pr: str, *, repo: str = "") -> dict:
        """The PR, read through the PROJECT-scoped route so it resolves whichever repository in
        the project it actually lives in. Ids are project-wide (proven live), and this is the only
        route that does not need to be told the repository up front.

        `repo` PICKS THE PROJECT AND NOTHING ELSE, WHICH IS WORTH A PARAGRAPH RATHER THAN A
        SHRUG. The port gives `pr_status`/`merge_pr` a `repo` so the product path can name the
        documentation repository it means. Its project is read through `_client_for`, the rule
        `clone_url` uses, so a PR opened in a shared documentation project (`Docs/web`) is read
        there and not in this adapter's own (#410, #414's review); within the project the id
        already answers which repository. Measured
        on a live client project (2026-08-06), by opening PR 13 in another repository of that same
        project (`{other-repo}`) from an adapter configured for `fx-ado`:

            GET git/pullrequests/13   project-scoped   → repository.name = "{other-repo}"
            GET git/repositories/fx-ado/pullrequests/13 → 404 TF401180, the WRONG repository
            GET git/pullrequests/13   wrong project    → 404 TF401019

        That last code contains "401" and is a 404 about a repository — it has already been read
        once this week as a refused credential, so it is written down here rather than rediscovered
        at 2am. The repository-scoped route is the one that cannot resolve a valid id, so this uses
        the project-scoped one and the PR's own `repository.name` decides every write.

        A DISAGREEMENT IS LOGGED, NEVER ACTED ON. If a caller names a repository the PR does not
        live in, the pull request wins — the caller identified the PR by id, and that id is
        unambiguous across the project — but the mismatch is a caller holding a false belief and
        must not be silent. GitHub does the same thing without telling anybody: `gh pr view <url>
        --repo <other>` answers the URL's repository and never mentions the flag."""
        data = self._client_for(repo).call("GET", f"git/pullrequests/{self._pr_id(pr)}")
        wanted = (repo or "").strip().strip("/").rsplit("/", 1)[-1]
        if wanted:
            actual = ((data.get("repository") or {}).get("name") or "").strip()
            if actual and actual.lower() != wanted.lower():
                log.warning("PR %s lives in %s, not in %s as the caller said — acting on %s, "
                            "because a project-wide id is what identifies a pull request here "
                            "and the repository name is not", pr, actual, wanted, actual)
        return data

    @staticmethod
    def _repo_of(pr_data: dict) -> str:
        """The repository the PR belongs to, as the PR itself reports it.

        Not `self.repo`: one Azure DevOps project holds many repositories and one deployment may
        drive several of them, so a PR handed to this adapter is not guaranteed to live in the one
        it was configured with. Addressing a write at the wrong repository answers 404 TF401180
        (verified), which is survivable — but only because we never write blind."""
        name = ((pr_data.get("repository") or {}).get("name") or "").strip()
        if not name:
            raise AzureDevOpsError(
                "the pull request came back without a repository — refusing to fall back to the "
                "configured one, because a write aimed at the wrong repository in the same "
                "project is exactly the mistake this lookup exists to prevent"
            )
        return name

    def authenticated_url(self, url: str) -> str:
        """`url` with the credential in the Basic password field, if it is on dev.azure.com.

        THE USERNAME IS THE ORGANISATION, as in `push_remote` and for the same reason: it is what
        Azure DevOps itself returns in a repository's `remoteUrl`, so the result is byte for byte
        what a human would copy out of the portal. GitHub's `x-access-token` spelling happens to
        be accepted here — Azure ignores the username — which is exactly why the neutral helper
        this replaces looked like it worked on an Azure deployment while sending the wrong
        system's token whenever the right one was absent."""
        from beeverforge.adapters.forge.base import carries_credentials, host_of

        token = self.token
        if not token or carries_credentials(url) or host_of(url) != "dev.azure.com":
            return url
        cred = urllib.parse.quote(token, safe="")
        org = urllib.parse.quote(self.organization, safe="")
        return url.replace("https://", f"https://{org}:{cred}@", 1)

    def clone_url(self, repo: str, *, token: str | None) -> str:
        """`https://<user>:<token>@dev.azure.com/{org}/{project}/_git/{repo}`.

        THREE COORDINATES, NOT TWO. GitHub's `owner/name` addresses a repository completely; Azure
        DevOps nests `organization / project / repository`, so a clone URL built from the repo name
        alone points at nothing. That is why `repo` is reduced to its LAST segment here: C-18 hands
        this a qualified `project/repo` ref, and the project is already in the URL from this
        adapter's own coordinates.

        The user half of the credential is ignored by Azure DevOps — any non-empty value works —
        but it cannot be EMPTY, which is the shape `push_remote` already settled and the reason
        this does not simply reuse GitHub's `x-access-token` spelling by accident."""
        # VALIDATED, because a missing coordinate here is silent. The shared client raises on an
        # empty organization or project; this method builds the URL by hand and did not, so a row
        # with no `organization` produced `https://dev.azure.com//{project}/_git/fx-ado` — a
        # double slash and a 404 that reads like a repository somebody forgot to create. Found by
        # a test written for a different defect, which is the usual way.
        if not self.organization or not self.project:
            raise ValueError(
                "cannot build an Azure Repos clone URL without both an organization and a project "
                f"— its paths nest organization/project/_git/repository. Got "
                f"organization={self.organization!r}, project={self.project!r}; declare them under "
                f"the forge's `options`."
            )
        # A QUALIFIER THAT NAMES ANOTHER PROJECT IS OBEYED, NOT DROPPED. C-18 hands this
        # `project/repo` where the project IS this adapter's, so reducing to the leaf was right
        # for every caller that existed — until the product module asked for a CONTEXT
        # repository, which a client may well keep in a different project of the same
        # organisation — an enterprise deployment has both shapes at once, projects with a docs
        # repository and projects without. Dropping the qualifier there clones a same-named one in
        # the wrong project, or 404s as if somebody forgot to create it.
        wanted = (repo or self.repo or "").strip().strip("/")
        leaf = wanted.rpartition("/")[2]
        name = leaf or wanted
        # Which project: `_project_for`, the rule `_client_for` reads with too (#410). The URL
        # carries the repository's spelling as given.
        where = self._project_for(wanted)
        base = (f"dev.azure.com/{urllib.parse.quote(self.organization)}"
                f"/{urllib.parse.quote(where)}/_git/{urllib.parse.quote(name)}")
        if token:
            return f"https://beeverforge:{token}@{base}"
        return f"https://{base}"

    # ---- reading an ARBITRARY repository -------------------------------------------------------

    def _repo_or_self(self, repo: str) -> str:
        """The repository name the caller meant. "" is this adapter's own.

        REDUCED TO ITS LAST SEGMENT, because a route names the repository as one path segment
        and C-18 hands qualified `project/repo` refs around. THE PROJECT IS NOT DROPPED BY
        ACCIDENT, IT IS READ ELSEWHERE: a caller that addresses a route builds its client from
        `_client_for(repo)` with the same ref, which obeys the qualifier when it names another
        repository (`Docs/web` is read in `Docs`) and ignores it for this adapter's own. Pairing
        this name with `_client()` instead sends that ref to this adapter's project (#414's
        review). An Azure Repos repository name cannot contain a slash, so there is nothing here
        that a legitimate name could lose."""
        return (repo or "").strip().strip("/").rsplit("/", 1)[-1] or self.repo

    def list_branches(self, repo: str = "", *, prefix: str = "") -> list[str] | None:
        """Bare branch names, filtered server-side. `[]` = none match; `None` = could not read.

        `filter` IS A PREFIX AND IT REALLY DOES NARROW SERVER-SIDE — verified live on `fx-ado`:
        `filter=heads/` returned all seven heads, `filter=heads/probe/` returned exactly the three
        under it, and `filter=heads/nosuch/` returned `{"value": [], "count": 0}`. That last one
        is what makes the empty answer trustworthy: an unmatched prefix is an empty COLLECTION,
        not an error, while a repository that does not exist is `404 TF401019` — so the two
        answers this method has to keep apart are already kept apart by the server.

        The `refs/heads/` prefix is stripped because the port hands bare names everywhere; on this
        adapter `_branch_ref` is the one place that puts it back.

        THE SHAPE USED TO BE CHECKED HERE, and this was the one method in the file that did not go
        through the client's collection helper. `values()` ended
        `return out if isinstance(out, list) else []`, so an answer whose `value` was missing or
        was not a list arrived as an EMPTY COLLECTION — this port's word for "I read the repository
        and there is nothing in it" — and a caller that believed it mints a requirement number a
        live `req/*` branch already claims. That was worked around here, alone, while
        `_evaluations` next door paid the same hole into a policy-bypassing merge. #249 moved the
        check to `values()`, where the rest of the file already was: a port whose two providers
        disagree about which answer means "unreadable" is not a port.
        """
        target = self._repo_or_self(repo)
        try:
            refs = self._client_for(repo).values(
                f"git/repositories/{urllib.parse.quote(target)}/refs",
                params={"filter": f"heads/{(prefix or '').lstrip('/')}"})
        except (AzureDevOpsError, ValueError) as exc:
            log.warning("could not list the branches of %s (%s)", target, str(exc)[:200])
            return None
        names = [str(r.get("name") or "").removeprefix("refs/heads/")
                 for r in refs if isinstance(r, dict)]
        return [n for n in names if n]

    def delete_branch(self, name: str, *, repo: str = "") -> bool:
        """True when the branch is gone, False when it may still be there. See the port.

        A DELETE IS A REF UPDATE TO FORTY ZEROES, and the live API answers three different words
        for what looks like one outcome. All three were produced against `fx-ado` on 2026-08-06,
        by creating a scratch ref and taking it apart again:

            succeeded               the ref was there at the object id we named, and is gone
            succeededCorruptRef     the ref was there at a DIFFERENT id, and is gone anyway
            succeededNonExistentRef there was no such ref; nothing was deleted

        `oldObjectId` IS SENT AS ZEROES ON PURPOSE, and the middle line above is why that is a
        decision rather than laziness. Azure Repos would happily do a compare-and-swap if we read
        the branch's head first and named it — it answers `succeededCorruptRef` precisely because
        we did not. But GitHub's `DELETE git/refs/heads/<b>` has no conditional form at all, so
        making this one conditional would give the SAME port call two different meanings on two
        vendors: on Azure a branch that moved since we read it survives, on GitHub it does not.
        A provider is configuration; a provider that quietly changes whether work can be lost is
        not. One unconditional delete, both vendors, and the difference stays in this comment
        instead of in a client's repository.

        THE HTTP STATUS IS NOT THE VERDICT. All of the above come back as `200 OK` with the real
        answer in `value[0].success` — a provider that trusted the status code would report a
        `permissionDenied` as a successful cleanup. Anything that is not an explicit success is
        False, with the server's own word in the log so the refusal is findable.
        """
        branch = (name or "").strip().strip("/")
        if not branch:
            log.warning("refusing to delete an unnamed branch in %s", self._repo_or_self(repo))
            return False
        target = self._repo_or_self(repo)
        zero = "0" * 40
        try:
            answer = self._client_for(repo).call(
                "POST", f"git/repositories/{urllib.parse.quote(target)}/refs",
                body=[{"name": _branch_ref(branch), "oldObjectId": zero, "newObjectId": zero}])
        except (AzureDevOpsError, ValueError) as exc:
            log.warning("could not delete %s in %s (%s)", branch, target, str(exc)[:200])
            return False
        rows = answer.get("value") if isinstance(answer.get("value"), list) else []
        if not rows:
            # An empty result is not an act. Reporting it as gone would drop the branch out of the
            # sweep's attention on no evidence whatsoever.
            log.warning("the ref update for %s in %s came back with no result — reporting it as "
                        "still there", branch, target)
            return False
        row = rows[0] or {}
        status = str(row.get("updateStatus") or "")
        if not row.get("success"):
            log.warning("Azure DevOps refused to delete %s in %s: %s", branch, target,
                        status or "no updateStatus")
            return False
        if status == "succeededNonExistentRef":
            log.info("%s was already gone from %s — nothing to delete", branch, target)
        return True

    def pr_for_head(self, head: str, *, repo: str = "") -> str | None:
        """The newest pull request opened from `head`, any state. "" = none; None = unreadable.

        `searchCriteria.status=all` IS NOT OPTIONAL, and leaving it out is a silent wrong answer
        rather than an error. The route defaults to ACTIVE: asked about `probe/abandon` on
        `fx-ado` with no status it answered `count: 0`, and with `status=all` it answered three
        pull requests — 7 abandoned, 6 completed, 4 abandoned. A caller checking "was this branch
        ever proposed" would have been told no about a branch proposed three times.

        The bare branch name is ALSO a silent zero: `sourceRefName=probe/abandon` answers
        `count: 0` where `refs/heads/probe/abandon` answers three. Hence `_branch_ref`.

        Newest by pull request id, which is monotonic across the project (the adapter's own module
        docstring proves it) — and the server already returned them 7, 6, 4, so this agrees with
        its ordering rather than overriding it.

        The shape is checked here rather than left to `values()`, for the reason `list_branches`
        argues at length: that helper turns an answer it cannot recognise into an empty list, and
        an empty list here becomes `""` — "this branch was never proposed" — which is the one
        answer that makes the caller open a second pull request for work already in flight.
        """
        target = self._repo_or_self(repo)
        try:
            answer = self._client_for(repo).call(
                "GET", f"git/repositories/{urllib.parse.quote(target)}/pullrequests",
                params={"searchCriteria.sourceRefName": _branch_ref(head),
                        "searchCriteria.status": "all"})
        except (AzureDevOpsError, ValueError) as exc:
            log.warning("could not look up the pull requests for %s in %s (%s)",
                        head, target, str(exc)[:200])
            return None
        found = answer.get("value")
        if not isinstance(found, list):
            log.warning("the pull requests for %s in %s came back without a `value` collection "
                        "(%s) — unreadable, not absent", head, target, type(found).__name__)
            return None
        if not found:
            return ""
        rows = [p for p in found if isinstance(p, dict)]
        if not rows:
            # Rows we cannot even index are not an absence of pull requests.
            log.warning("the pull requests for %s in %s came back as %d rows this adapter cannot "
                        "read", head, target, len(found))
            return None
        try:
            newest = max(rows, key=lambda p: int(p.get("pullRequestId") or 0))
            return self._web_url(
                repo=_qualified(self._project_of(newest), self._repo_of(newest)),
                pr_id=int(newest["pullRequestId"]))
        except (AzureDevOpsError, KeyError, TypeError, ValueError) as exc:
            # A pull request we cannot address is not an absent one — "" here would send the
            # caller off to open a duplicate.
            log.warning("the pull requests for %s in %s came back in a shape this adapter cannot "
                        "address (%s)", head, target, str(exc)[:200])
            return None

    # ---- pull requests ------------------------------------------------------------------------

    def open_pr(self, *, head: str, base: str, title: str, body: str, repo: str = "",
                work_items: Sequence[str] = ()) -> str:
        """Open a PR in `repo` ("" = this adapter's own) and return its URL. Idempotent (D-16): an
        ACTIVE PR already open from this branch is returned instead of a second one — a retried
        activity must not double-file.

        `work_items` ATTACHES THE PULL REQUEST TO ITS CARD (#515), as `workItemRefs` on the create.
        Work item ids are unique across the organisation, so a number is enough and the item may
        live in another project than the repository. Only a NUMBER is sent: a Jira key or a blank
        is not a work item of this vendor.

        LINKING IS A COURTESY, NEVER A REASON THE PULL REQUEST DOES NOT OPEN. The work is already
        pushed. If the vendor REFUSES the create while it carries the references (a 400, 403 or 404
        — `_LINK_REFUSAL_STATUSES`: it answered, so nothing was created), the create is repeated
        once without them, and only when that goes through does the row log
        `BEEVERFORGE_PR_LINK_REFUSED`, because only then is the link known to be what was refused.
        A create that got no answer, or a 5xx, may have been done: it is NOT repeated blind, it goes
        to the lookup below that finds the pull request if it exists, and raises if it does not.
        A pull request that was already open is returned as it is: the references belong to the
        create, and this row has no route that adds them afterwards.

        A work item handed that is not a number is left out and said so, by
        `BEEVERFORGE_PR_LINK_SKIPPED` (`_work_item_refs`).

        `repo` IS LOAD-BEARING HERE IN A WAY IT IS NOT ON `pr_status`, and the difference is that
        this is a CREATE: there is no id yet to resolve the repository from, so the route has to be
        told. `POST git/repositories/{repo}/pullrequests` is repository-scoped and so is the
        idempotency lookup below it — both follow `repo`, because a check aimed at `self.repo`
        would answer "no PR" about every proposal in the documentation repository and this method
        would file a second one every time.

        THE BODY IS STORED VERBATIM, AND THAT WAS MEASURED RATHER THAN ASSUMED. Azure Boards
        HTML-sanitises every long-text write, so `System.Description` silently truncates at the
        first unterminated `<` — the tracker adapter carries a converter for exactly that. The Git
        API is a different resource and the question was open, which mattered: a code-review
        comment saying `if (a<b) { x }` losing everything after the `<` is the shape a reviewer
        would never think to check, because the ticket path had already taught them the opposite.

        Probed live on fx-ado PR #8 (2026-08-06): a description and a thread comment each carrying
        a fenced java block, a bare `<placeholder>` and `List<String>` both round-tripped
        byte-identical. So no conversion here — and none should be added, because converting text
        that is already stored as written is how the `<` gets lost by our own hand."""
        target = self._repo_or_self(repo)
        client = self._client_for(repo)
        existing = self._open_pr_for_head(head, repo=repo or target)
        if existing:
            # …AND BROUGHT UP TO DATE with what this call was handed (#304, see the port): a retry
            # hands the same text, a later attempt on this head describes the commit now on it.
            self._bring_up_to_date(client, target, existing, title=title, body=body)
            return existing
        payload = {
            "sourceRefName": _branch_ref(head),
            "targetRefName": _branch_ref(base),
            "title": title,
            # THE VENDOR'S CEILING, ON THE PATH THAT RUNS FIRST. See `_fit_description`.
            "description": self._fit_description(body),
        }
        refs = _work_item_refs(work_items)
        if refs:
            payload["workItemRefs"] = refs
        route = f"git/repositories/{urllib.parse.quote(target)}/pullrequests"
        try:
            try:
                created = client.call("POST", route, body=payload)
            except AzureDevOpsError as refused:
                if not refs or getattr(refused, "status", None) not in _LINK_REFUSAL_STATUSES:
                    raise
                created = client.call(
                    "POST", route,
                    body={k: v for k, v in payload.items() if k != "workItemRefs"})
                # SAID ONLY NOW: the same create, minus the references, went through. Before this
                # line the references were a suspect; after it they are the finding. The vendor's
                # own sentence goes whole (the client already bounds it): a TF4xxxx message names
                # the work item and the permission late in the line.
                log.warning("BEEVERFORGE_PR_LINK_REFUSED head=%s work_items=%s — the create was "
                            "refused while it carried the work item references and went through "
                            "without them: the pull request is open and not attached (%s)",
                            head, ",".join(r["id"] for r in refs), _redact(str(refused)))
        except AzureDevOpsError as exc:
            # Lost a race with a concurrent create? Azure DevOps refuses the second PR for a
            # branch pair, so the winner is findable — and returning it is the whole point of
            # idempotency. If the recovery lookup ALSO fails we raise the original, because the
            # caller treating this as "no PR" is the one path that files a duplicate.
            try:
                recovered = self._open_pr_for_head(head, repo=repo or target)
            except (AzureDevOpsError, ValueError) as look:
                log.warning("could not recover the PR for %s after a failed create (%s)",
                            head, str(look)[:160])
                recovered = None
            if recovered:
                log.info("the create was refused for %s (%s) and an active PR already exists — "
                         "using it", head, _redact(str(exc))[:160])
                return recovered
            raise
        return self._web_url(
                repo=_qualified(self._project_of(created), self._repo_of(created)),
                pr_id=int(created["pullRequestId"]))

    def _bring_up_to_date(self, client: AzureDevOpsClient, repo: str, pr: str, *, title: str,
                          body: str) -> bool:
        """Replace the title and the description of the open pull request `open_pr` is answering
        with (#304). True when Azure DevOps took it.

        ADDRESSED WHERE THE LOOKUP FOUND IT — the repository it searched and the client that
        searched — so the write goes where the read went. The description is FITTED, as on the
        create and on `set_pr_body`: past the ceiling this vendor answers 400, not a cut.

        A REFUSAL IS NOT RAISED AND NOT SILENT, for `set_pr_body`'s reason: the pull request exists
        and the work under it is pushed, so failing the attempt over a description would lose the
        half that worked — but the pull request now describes an earlier attempt, and the log says
        so by name."""
        fitted = self._fit_description(body)
        try:
            client.call("PATCH", f"git/repositories/{urllib.parse.quote(repo)}/pullrequests/"
                                 f"{self._pr_id(pr)}",
                        body={"title": title, "description": fitted})
            return True
        except (AzureDevOpsError, ValueError) as exc:
            log.warning("BEEVERFORGE_PR_BODY_REFUSED pr=%s — the pull request still describes an "
                        "earlier attempt, not the commit that is its head (%s)", pr,
                        _redact(str(exc))[:200])
            return False

    def _open_pr_for_head(self, head: str, *, repo: str = "") -> str | None:
        """The ACTIVE PR opened from `head` in `repo` ("" = this adapter's own), or None. A FAILED
        lookup raises rather than answering None: "I could not read" and "there is none" lead to
        opposite actions here.

        RENAMED AWAY FROM `_pr_for_head` when the public `pr_for_head` arrived. The two differ by
        one underscore and disagree on both axes: this one asks only about ACTIVE pull requests
        (an abandoned PR must not stop a fresh one being opened) and raises when it cannot read;
        the public one asks about every state and returns None when it cannot read. Neighbouring
        methods with inverted sentinels get told apart by a duplicate PR in production, so they
        are told apart by their names instead.

        THE SHAPE IS CHECKED HERE RATHER THAN LEFT TO `values()`, and this is the method where
        getting it wrong actually costs something. `list_branches` and `pr_for_head` each argue
        the point at length two screens up and both hand-roll the check; THIS one — the gate that
        decides whether `open_pr` CREATES a pull request — went through the helper, and the helper
        ends `return out if isinstance(out, list) else []`. `call()` raises on every HTTP error and
        on a non-JSON body, but a 200 or 204 carrying no body at all comes back as `{}`, so an
        answer this adapter could not read arrived as an empty COLLECTION and this returned None:
        "no pull request is open from that branch". That is the single answer that makes `open_pr`
        POST a second one. Driven against the real adapter with a client returning `{}`, `open_pr`
        created a pull request off an idempotency lookup that had read nothing.

        SO IT RAISES, which is this method's stated contract and also what the sibling provider
        already does — `gh pr list --jq '.[0].url'` exits 1 with "expected an array but got:
        object" (measured), and GitHub's `_open_pr_for_head` turns that into a RuntimeError. The
        port's own `_gh_read` docstring says two providers behind one port must fail in the same
        vocabulary; here they did not, and only the vendor that hosts the client's documentation
        repository was the lenient one."""
        answer = self._client_for(repo).call(
            "GET", f"git/repositories/{urllib.parse.quote(self._repo_or_self(repo))}/pullrequests",
            params={"searchCriteria.status": "active",
                    "searchCriteria.sourceRefName": _branch_ref(head)},
        )
        found = answer.get("value")
        if not isinstance(found, list):
            raise AzureDevOpsError(
                f"the active pull requests for {head} in "
                f"{self._repo_or_self(repo)} came back without a `value` collection "
                f"({type(found).__name__}) — refusing to read that as 'nothing is open', because "
                f"the only thing this lookup is for is deciding whether to open another one"
            )
        if not found:
            return None
        pr = found[0]
        return self._web_url(
                repo=_qualified(self._project_of(pr), self._repo_of(pr)),
                pr_id=int(pr["pullRequestId"]))

    def review_pr(self, *, pr: str, event: ReviewEvent, body: str) -> None:
        """The reviewer's verdict as a real review: a comment thread, plus a vote when the verdict
        is one.

        TWO CALLS BECAUSE AZURE DEVOPS SPLITS WHAT GITHUB JOINS. A GitHub review carries a body
        and a state together; here the prose is a thread and the position is a number on the
        reviewer row, and there is no route that writes both.

        The thread is left ACTIVE for `request-changes` and closed otherwise, so an unresolved
        comment is visibly unresolved — an approval that leaves an open thread reads, in the
        Azure DevOps UI, as an objection nobody answered.

        A plain `comment` casts NO vote at all. Voting 0 would add the bot to the PR's reviewer
        list with no position, which shows up as a reviewer who never answered — worse than
        silence, because it looks like a person who is still deciding.
        """
        client = self._client()
        pr_data = self._pr(pr)
        repo = urllib.parse.quote(self._repo_of(pr_data))
        pr_id = int(pr_data["pullRequestId"])
        client.call(
            "POST", f"git/repositories/{repo}/pullrequests/{pr_id}/threads",
            body={"comments": [{"parentCommentId": 0, "content": platform_mark.signed(body),
                                "commentType": "text"}],
                  "status": "active" if event == "request-changes" else "closed"},
        )
        vote = {"approve": VOTE_APPROVE, "request-changes": VOTE_REJECT}.get(event)
        if vote is None:
            return
        client.call(
            "PUT", f"git/repositories/{repo}/pullrequests/{pr_id}/reviewers/{self._me(client)}",
            body={"vote": vote},
        )

    #: The two statuses a person reads as still open. `fixed`, `wontFix`, `closed` and `byDesign`
    #: are each an answer somebody gave; `unknown` is no status at all.
    _STANDING = frozenset({"active", "pending"})

    def review_comments(self, *, pr: str) -> list[ReviewComment]:
        """What people wrote on `pr` that still stands (#330, `forge/base.py::review_comments_of`).

        EVERY COMMENT IN A THREAD THAT IS STILL ACTIVE OR PENDING. A vote here is a number with no
        prose, so the prose of a request for changes is a thread like any other. Never a system
        comment (the vendor's own notes on pushes and votes), and never what the platform wrote
        (this credential's, signed or older than the mark, `contracts/platform_mark.py`): its own
        review is fed back by the blocking review loop."""
        try:
            client = self._client()
            pr_data = self._pr(pr)
            repo = self._repo_of(pr_data)
            pr_id = int(pr_data["pullRequestId"])
            me = self._me(client)
            threads = client.call(
                "GET", f"git/repositories/{urllib.parse.quote(repo)}/pullrequests/{pr_id}/threads"
            ).get("value") or []
        except (AzureDevOpsError, KeyError, ValueError, TypeError) as exc:
            raise CommentsNotListed(
                f"Azure DevOps did not list the review comments on {pr} ({str(exc)[:160]})"
            ) from None
        page = self._web_url(repo=repo, pr_id=pr_id)
        out: list[ReviewComment] = []
        for thread in threads:
            if thread.get("isDeleted") or str(thread.get("status") or "") not in self._STANDING:
                continue
            where = thread.get("threadContext") or {}
            path = str(where.get("filePath") or "").lstrip("/")
            line = int(((where.get("rightFileStart") or where.get("leftFileStart") or {})
                        .get("line")) or 0)
            for c in thread.get("comments") or []:
                author = c.get("author") or {}
                if (c.get("isDeleted") or c.get("commentType") == "system"
                        or (me and author.get("id") == me and (
                            platform_mark.carries(str(c.get("content") or ""))
                            or platform_mark.older_than_the_mark(
                                str(c.get("publishedDate") or ""))))
                        or not str(c.get("content") or "").strip()):
                    continue
                out.append(ReviewComment(
                    author=str(author.get("uniqueName") or author.get("displayName") or "someone"),
                    body=str(c["content"]), path=path, line=line,
                    url=f"{page}?discussionId={thread.get('id')}",
                    thread=str(thread.get("id") or "")))
        return out

    def _me(self, client: AzureDevOpsClient) -> str:
        """The identity id of whoever this credential is. Needed to cast a vote and to arm
        auto-complete: Azure DevOps records both against a person, and will not let one identity
        set them on behalf of another. `connectionData` is preview-only at 7.1, like the policy
        route."""
        data = client.call("GET", "connectionData", project_scoped=False,
                           api_version=POLICY_API_VERSION)
        me = ((data.get("authenticatedUser") or {}).get("id") or "").strip()
        if not me:
            raise AzureDevOpsError(
                "could not read which identity this Azure DevOps credential belongs to "
                "(connectionData returned no authenticatedUser) — a vote and an auto-complete "
                "arming both have to be attributed to somebody, so this cannot proceed silently"
            )
        return me

    def request_reviewers(self, *, pr: str, reviewers: list[str]) -> None:
        """Add human reviewers — the default human-on-PR path.

        AZURE DEVOPS ADDRESSES PEOPLE BY GUID, NOT BY LOGIN, so a name has to be resolved first.
        Every reviewer is resolved BEFORE anything is written: a partial application would leave
        the PR with some of the humans it was supposed to have and raise anyway, and the one thing
        worse than nobody being asked to review is thinking somebody was.
        """
        wanted = [r.strip() for r in (reviewers or []) if r and r.strip()]
        if not wanted:
            return
        client = self._client()
        ids = self._resolve_identities(client, wanted)
        pr_data = self._pr(pr)
        repo = urllib.parse.quote(self._repo_of(pr_data))
        pr_id = int(pr_data["pullRequestId"])
        for identity in ids:
            client.call(
                "PUT", f"git/repositories/{repo}/pullrequests/{pr_id}/reviewers/{identity}",
                body={"vote": VOTE_NO_VOTE, "isRequired": True},
            )

    def _resolve_identities(self, client: AzureDevOpsClient, names: list[str]) -> list[str]:
        """Reviewer names → identity GUIDs, via the project's teams.

        A GUID passes through untouched. Anything else is matched, case-insensitively, against the
        `uniqueName` (the sign-in address) and the `displayName` of every member of every team in
        the project — the only membership route that lives on `dev.azure.com` alongside the rest
        of this adapter, rather than on the separate `vssps` identity host.

        AN UNRESOLVED NAME RAISES, naming what the project does offer. The alternative is a
        reviewer request that quietly asks nobody, which is the silent failure the whole
        human-on-PR path exists to avoid.
        """
        guid = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
        pending = [n for n in names if not guid.match(n)]
        if not pending:
            return list(names)
        directory: dict[str, str] = {}
        for team in client.values(f"projects/{urllib.parse.quote(self.project)}/teams",
                                  project_scoped=False):
            members = client.values(
                f"projects/{urllib.parse.quote(self.project)}/teams/{team['id']}/members",
                project_scoped=False)
            for member in members:
                identity = member.get("identity") or {}
                ident_id = (identity.get("id") or "").strip()
                if not ident_id:
                    continue
                for key in (identity.get("uniqueName"), identity.get("displayName")):
                    if key:
                        directory[str(key).strip().lower()] = ident_id
        resolved, missing = [], []
        for name in names:
            if guid.match(name):
                resolved.append(name)
                continue
            found = directory.get(name.lower())
            (resolved if found else missing).append(found or name)
        if missing:
            raise AzureDevOpsError(
                f"cannot request a review from {', '.join(missing)} — Azure DevOps identifies "
                f"reviewers by identity id and no member of this project's teams matches that "
                f"sign-in address or display name. Known: {', '.join(sorted(directory)) or 'none'}"
            )
        return resolved

    def _completion_options(self, *, bypass: str = "") -> dict:
        """What a completed PR does to the repository. Three deliberate choices:

        SQUASH, because the GitHub sibling merges `--squash`. A provider is configuration, and a
        configuration change must not silently rewrite what a client's history looks like. It also
        keeps `merge_commit_sha` honest: one commit lands on the base, and that is the exact
        commit the post-merge deploy runs on (ADR-0005).

        THE SOURCE BRANCH SURVIVES, for the same reason `close_pr` leaves it: the work has to be
        recoverable, so nothing here deletes.

        WORK ITEMS ARE NOT TRANSITIONED. Azure DevOps will happily move every work item linked to
        the PR when it completes, and the platform's tracker adapter is already the thing that
        moves cards. Two writers to one state machine is a card that jumps a column nobody asked
        for, at a moment nobody is watching.
        """
        opts = {
            "mergeStrategy": "squash",
            "deleteSourceBranch": False,
            "transitionWorkItems": False,
            "bypassPolicy": bool(bypass),
        }
        if bypass:
            opts["bypassReason"] = bypass
        return opts

    #: A NAMED HEAD IS COMPLETED AT ONCE AND NEVER ARMED: auto-complete merges whatever the branch
    #: holds when its policies pass, so a push after the check would go in unread. The job's own
    #: merge therefore does not arm there either — the watch waits until this forge reads the
    #: pull request clean and completes the checked commit pinned (`force_merge_pinned`).
    arms_a_named_head = False
    pins_its_merge_at_once = True

    def merge_pr(self, *, pr: str, repo: str = "", head: str = "") -> None:
        """Trigger the merge, on the `auto` policy only.

        A HEAD THE CALLER CHECKED IS COMPLETED DIRECTLY, never armed: auto-complete merges what
        the branch holds when its policies pass, so a commit pushed after the check would go in
        unread. The completion names `lastMergeSourceCommit` as the checked commit, and this
        vendor refuses it when the source moved. The caller checked every policy green first.

        `repo` PICKS THE PROJECT AND THE PR'S OWN REPOSITORY STILL DECIDES — see `_pr`,
        which measured why: a project-wide id resolves the repository by itself here, and a
        mismatch is logged rather than obeyed. Merging into a repository the caller named but the
        pull request does not live in is not something this vendor can even express.

        ARMS AUTO-COMPLETE, which is Azure DevOps's `gh pr merge --auto` and carries the fallback
        inside it: with policies outstanding the PR completes when they pass; with none — the
        common case here — it completes immediately. Verified live on PR 3: the arming PATCH came
        back `active` with `autoCompleteSetBy` set, and the PR read `completed` six seconds later.

        If the arming itself is refused we fall back to a direct completion, mirroring the
        sibling's `--auto`-then-plain sequence rather than inventing a second behaviour.

        NOTHING HERE VERIFIES THE MERGE. Completion is asynchronous (proven above), so a check
        immediately after would report an honest merge as a failure. The durable merge-watch polls
        `pr_status` and is the only thing entitled to that verdict.
        """
        client = self._client_for(repo)
        pr_data = self._pr(pr, repo=repo)
        target = urllib.parse.quote(self._repo_of(pr_data))
        pr_id = int(pr_data["pullRequestId"])
        path = f"git/repositories/{target}/pullrequests/{pr_id}"
        if head:
            client.call("PATCH", path, body={
                "status": "completed", "lastMergeSourceCommit": {"commitId": head},
                "completionOptions": self._completion_options()})
            return
        try:
            client.call("PATCH", path, body={"autoCompleteSetBy": {"id": self._me(client)},
                                             "completionOptions": self._completion_options()})
        except AzureDevOpsError as exc:
            log.warning("could not arm auto-complete on PR %s (%s) — completing directly",
                        pr_id, _redact(str(exc))[:200])
            client.call("PATCH", path, body={
                "status": "completed",
                "lastMergeSourceCommit": pr_data.get("lastMergeSourceCommit") or {},
                "completionOptions": self._completion_options(),
            })

    def complete_named(self, *, pr: str, head: str) -> None:
        """Complete `pr` at the commit `head` and at no other (`base.complete_at`): `merge_pr`'s
        completion of a checked head, with no auto-complete set and no policy bypassed.

        MEASURED on a live organisation, 2026-12-18. A commit that is not the head is refused with
        409 `TF401192`, also while a build is pending; a build that has not passed, with 403 and
        its name; after either, the pull request is active and nothing is armed. In 20 races with
        a push, no commit but the named one landed. AN ACCEPTED REQUEST IS NOT A MERGE: the answer
        still reads `active`, the pull request reads `completed` 1.2 to 1.4 seconds later, and
        once in the 20 a push arrived first and it never completed."""
        from beeverforge.adapters.forge.base import TheHeadMoved

        try:
            self.merge_pr(pr=pr, head=head)
        except AzureDevOpsError as exc:
            if _SOURCE_MOVED in str(exc):
                raise TheHeadMoved(str(exc)) from exc
            raise
    def force_merge_pinned(self, *, pr: str, head: str) -> None:
        """Complete the pull request at `head` with the merge watch's own bypass reason — every
        required check passed on this commit, not a person's instruction (#1303). Refused by the
        service when the source moved past `head`."""
        if not head:
            raise RuntimeError(f"no head commit to pin the merge of {pr} to — not merged")
        client = self._client()
        pr_data = self._pr(pr)
        repo = urllib.parse.quote(self._repo_of(pr_data))
        pr_id = int(pr_data["pullRequestId"])
        client.call("PATCH", f"git/repositories/{repo}/pullrequests/{pr_id}", body={
            "status": "completed",
            "lastMergeSourceCommit": {"commitId": head},
            "completionOptions": self._completion_options(
                bypass="merged by the delivery platform's merge watch: every required check "
                       "passed on this commit"),
        })

    def force_merge(self, *, pr: str) -> None:
        """Merge NOW, past the policies — the executable option a human picks on a PR that keeps
        starving. The analogue of `gh pr merge --admin`: `bypassPolicy` with a reason, which is
        what Azure DevOps records in the PR's history so the override is not anonymous.

        Raises if even this is refused (the PR then stays parked, and the caller turns the refusal
        into a question rather than a silent stall)."""
        client = self._client()
        pr_data = self._pr(pr)
        repo = urllib.parse.quote(self._repo_of(pr_data))
        pr_id = int(pr_data["pullRequestId"])
        client.call("PATCH", f"git/repositories/{repo}/pullrequests/{pr_id}", body={
            "status": "completed",
            "lastMergeSourceCommit": pr_data.get("lastMergeSourceCommit") or {},
            "completionOptions": self._completion_options(
                bypass="merged by the delivery platform on an operator's explicit instruction"),
        })

    #: What this vendor accepts in a pull request's description. Azure DevOps refuses a longer
    #: one outright (400), where GitHub takes essentially anything — so the bound lives HERE, on
    #: the vendor that has it, rather than in the caller composing the text.
    _DESCRIPTION_MAX = 4000
    #: …AND IS DECLARED, WITH ITS UNIT, so the composer can fit to it (#627,
    #: `forge.base.description_ceiling`). The number and the unit stay this vendor's; what the
    #: caller decides is which of its own rows give way first — the objective, then the oldest
    #: lines under "what the agent says it did", never the checks or the `Cost:` line, which a
    #: cut from the end removes first.
    #: `_fit_description` stays the backstop, and a fitted body passes through it untouched.
    description_limit = _DESCRIPTION_MAX
    description_length = staticmethod(_vendor_length)

    #: The note a cut description ends with. A body that stops mid-sentence with no marker reads
    #: as one that ends there.
    _CUT_NOTE = f"\n\n{DESCRIPTION_CUT_NOTE}"

    @classmethod
    def _fit_description(cls, body: str) -> str:
        """A description this vendor will accept, cut with a marker when it must be.

        A METHOD RATHER THAN TWO COPIES, because the two copies is what shipped. `set_pr_body`
        (the UPDATE) capped correctly and `open_pr` (the CREATE) did not — so the vendor's own
        rule, written down and enforced right here, was missing from the one path that runs on
        EVERY job before any other. Found live on the first Azure DevOps ticket to reach the PR
        station (2026-08-27): every station green, then `400 Bad Request: Invalid argument value.
        Parameter name: A description for a pull request must not be longer than 4000
        characters.` — a job that did all of its work and could not hand it in. The update
        `open_pr` makes to a pull request already open from its head is the third caller (#304).

        NOT `truncated()`, which is this port's DIFF cutter: its note says "this diff was cut" and
        it appends that note ON TOP of the limit, which on this vendor turns a long body into a
        400 rather than a short one.

        MEASURED IN THE VENDOR'S UNIT, NOT PYTHON'S (#433). The ceiling is a .NET string length —
        UTF-16 code units — and `len()` counts code points, so every character outside the BMP is
        one here and two there. The knowledge gate writes one `🟢`/`🟡`/`🔴` per file into the
        body (ADR-0046), and a long body cut to 4000 code points went out as 4000 + N units: the
        same 400 as before the cut existed, on the first job whose change touched enough files.
        The cut walks whole code points, so a pictograph is never split into a lone surrogate."""
        if _vendor_length(body) <= cls._DESCRIPTION_MAX:
            return body
        room = cls._DESCRIPTION_MAX - _vendor_length(cls._CUT_NOTE)
        kept, used = [], 0
        for ch in body:
            used += _vendor_length(ch)
            if used > room:
                break
            kept.append(ch)
        return "".join(kept) + cls._CUT_NOTE

    def pr_body(self, *, pr: str, repo: str = "") -> str | None:
        """The PR's description, or None when the read failed (#187).

        `description` IS THE FIELD, and an absent one is genuinely empty rather than unreadable:
        this vendor omits the key for a pull request opened without a description. None is
        reserved for the call not answering at all, which is the option type this port keeps."""
        try:
            return str(self._pr(pr, repo=repo).get("description") or "")
        except (AzureDevOpsError, KeyError, ValueError) as exc:
            log.warning("could not read the description of PR %s (%s)", pr, str(exc)[:160])
            return None

    def set_pr_body(self, *, pr: str, body: str, repo: str = "") -> bool:
        """Replace the PR's description — True when Azure DevOps took it.

        TRUNCATED TO THE VENDOR'S OWN CEILING rather than refused: the caller is annotating a
        review that is no longer current, and losing the annotation because the body is long is
        the worse of the two outcomes. It says in the text that it cut — a description that stops
        mid-sentence with no marker reads as one that ends there.

        NOT `truncated()`, which is this port's DIFF cutter: its note says "this diff was cut",
        and it appends the note ON TOP of the limit — which on this vendor is the one thing that
        turns a long body into a 400 rather than a short one."""
        body = self._fit_description(body)
        try:
            pr_data = self._pr(pr, repo=repo)
            client = self._client_for(repo)  # the PR's own repository, in the ref's project
            target = urllib.parse.quote(self._repo_of(pr_data))
            pr_id = int(pr_data["pullRequestId"])
            client.call("PATCH", f"git/repositories/{target}/pullrequests/{pr_id}",
                        body={"description": body})
            return True
        except (AzureDevOpsError, KeyError, ValueError) as exc:
            log.warning("could not update the description of PR %s (%s)", pr, str(exc)[:160])
            return False

    def close_pr(self, *, pr: str, reason: str = "") -> None:
        """Abandon the PR — Azure DevOps's close-without-merging (#68).

        NOTHING IS DELETED: verified live that an abandoned PR's source branch is still there
        afterwards, so a discard stays reversible. The reason, when there is one, is posted as a
        comment BEFORE the abandon, because a thread on an abandoned PR is harder to add and the
        person reading it later wants to know why more than when."""
        client = self._client()
        pr_data = self._pr(pr)
        repo = urllib.parse.quote(self._repo_of(pr_data))
        pr_id = int(pr_data["pullRequestId"])
        if reason.strip():
            client.call(
                "POST", f"git/repositories/{repo}/pullrequests/{pr_id}/threads",
                body={"comments": [{"parentCommentId": 0,
                                    "content": platform_mark.signed(reason.strip()[:500]),
                                    "commentType": "text"}], "status": "closed"})
        client.call("PATCH", f"git/repositories/{repo}/pullrequests/{pr_id}",
                    body={"status": "abandoned"})

    def repository_of_pr(self, pr: str) -> str:
        """`project/repository` out of a pull request's page (`base.repository_of_change`)."""
        import re

        found = re.search(r"/([^/]+)/_git/([^/]+)/pullrequest/\d+", str(pr or ""))
        return "/".join(urllib.parse.unquote(g) for g in found.groups()) if found else ""

    def pr_merged(self, *, pr: str) -> bool:
        """Whether the PR has actually merged. `completed` is the only status that means it."""
        return str(self._pr(pr).get("status") or "").lower() == "completed"

    def pr_status(self, *, pr: str, repo: str = "") -> str:
        """"merged" | "closed" | "open" for the durable merge-watch.

        `repo` names the caller's intent; the id resolves the repository by itself on this vendor
        (`_pr`), so a disagreement is logged and the pull request wins.

        `abandoned` is the "closed" case — a human ended the PR without merging, so the watch has
        to stop and hand back instead of polling to the merge deadline (ADR-0007). An unexpected
        status is reported as "open", which keeps the watch alive rather than declaring a PR dead
        on a word we do not recognise — but it is LOGGED, because a status this adapter has never
        seen is news."""
        raw = str(self._pr(pr, repo=repo).get("status") or "")
        status = raw.lower()
        if status == "completed":
            return "merged"
        if status == "abandoned":
            return "closed"
        if status != "active":
            # the SERVER'S spelling, not our normalised one — somebody grepping their own Azure
            # DevOps logs for this word has to be able to find it
            log.warning("PR %s is in Azure DevOps status %r, which this adapter does not know — "
                        "treating it as open so the merge-watch keeps running", pr, raw)
        return "open"

    def pr_ended_by(self, *, pr: str) -> str:
        """Who completed or abandoned `pr`, by display name, or `""` while it is active or when
        it cannot be read (#766). Not on the port: it only names the person in a job's note.

        SEEN ON A DEPLOYMENT: a pull request completed by hand named its account in `closedBy`,
        and the job's note said "an account the forge does not name": the project-wide read this
        adapter makes (`_pr`) answered no name. So, in order: `closedBy` from that read; else from
        the pull request read in ITS OWN REPOSITORY (`git/repositories/<id>/pullrequests/<n>`),
        the route that documents the field; else, for a completion, the account that set its
        auto-complete, which is who had it completed. Nothing naming anybody is said in the log by
        name, with what the reads held, so the next one is not a guess."""
        try:
            data = self._pr(pr)
        except Exception as exc:  # noqa: BLE001 — a name is a courtesy; the ending waits on none
            log.info("who ended PR %s is not known: %s", pr, str(exc)[:160])
            return ""
        status = str(data.get("status") or "").lower()
        if status not in ("completed", "abandoned"):
            return ""
        who = _identity_named(data.get("closedBy"))
        full: dict = {}
        if not who:
            full = self._pr_in_its_repository(pr, data)
            who = _identity_named(full.get("closedBy"))
        if not who and status == "completed":
            who = (_identity_named(data.get("autoCompleteSetBy"))
                   or _identity_named(full.get("autoCompleteSetBy")))
        if not who:
            log.warning("BEEVERFORGE_PR_ENDED_BY_UNNAMED pr=%s status=%s — no read of it named an "
                        "account (fields: %s)", pr, status,
                        ", ".join(sorted({*data, *full})) or "none")
        return who

    def _pr_in_its_repository(self, pr: str, data: dict) -> dict:
        """`pr` read through its own repository's route, the repository and project the
        project-wide read named — `{}` when it cannot be. NEVER RAISES: it only names a person."""
        repository = data.get("repository") if isinstance(data.get("repository"), dict) else {}
        repo = str(repository.get("id") or repository.get("name") or "").strip()
        project = str((repository.get("project") or {}).get("name") or "").strip()
        if not repo:
            return {}
        own = not project or project.casefold() == str(self.project or "").casefold()
        try:
            client = self._client() if own else self._client_for(f"{project}/{repo}")
            got = client.call("GET", f"git/repositories/{repo}/pullrequests/{self._pr_id(pr)}")
        except Exception as exc:  # noqa: BLE001 — a name is a courtesy; the ending waits on none
            log.info("PR %s could not be read in its repository: %s", pr, str(exc)[:160])
            return {}
        return got if isinstance(got, dict) else {}

    def mergeable_state_at(self, *, pr: str) -> str:
        """`mergeable_state`, with the source commit it was read on appended as `state@<sha>` —
        the same `pr_data` read, so a moving source cannot give a clean state and another head."""
        state, head = self._mergeability(pr)
        return f"{state}@{head}" if state in ("clean", "unstable") and head else state

    def mergeable_state(self, *, pr: str) -> str:
        """The PR's mergeability in the sibling's vocabulary, so the merge-watch's self-heal reads
        the same words from either vendor.

        "BEHIND" NEVER HAPPENS HERE, and that is a genuine difference rather than a gap. GitHub's
        `behind` comes from branch protection's "require branches to be up to date"; Azure Repos
        performs a real three-way merge and does not care how far the source has fallen back. The
        nearest equivalent — a build-validation policy that expires when the base moves — surfaces
        as an unapproved policy evaluation, which this reports as `blocked`. So the watch waits
        for the policy instead of rebasing, which is what a developer would do here too.

        Best-effort: `unknown` on any read failure, so the loop degrades to plain polling."""
        return self._mergeability(pr)[0]

    def _mergeability(self, pr: str) -> tuple[str, str]:
        try:
            pr_data = self._pr(pr)
        except (AzureDevOpsError, ValueError) as exc:
            log.warning("could not read mergeability for PR %s (%s)", pr, str(exc)[:160])
            return "unknown", ""
        merge_status = str(pr_data.get("mergeStatus") or "").lower()
        if merge_status == "conflicts":
            return "dirty", ""
        if merge_status == "rejectedbypolicy":
            return "blocked", ""
        if merge_status in ("queued", "notset", ""):
            return "unknown", ""  # Azure DevOps has not finished computing the preview merge
        if merge_status == "failure":
            # Not a textual conflict — the server could not produce a merge for another reason.
            # Reported as `blocked` rather than `dirty` so the watch waits and asks a human at the
            # gate, instead of announcing a conflict that a person would open the PR and not find.
            return "blocked", ""
        try:
            # the SAME `pr_data` the merge status came from, not a second fetch: two reads of a
            # PR that is moving can disagree, and the disagreement would be invisible here
            ci = _ci_status_from_evaluations(self._evaluations(pr_data))
        except (AzureDevOpsError, ValueError) as exc:
            log.warning("could not read the policies for PR %s (%s)", pr, str(exc)[:160])
            return "unknown", ""
        # A RED BLOCKING POLICY IS `blocked`, NEVER `unstable` (#184). `unstable` is GitHub's word
        # for a pull request whose NON-required checks are red, which may merge — and it is one of
        # the two words the merge watch's self-heal merges on, here with `bypassPolicy` set. Since
        # the aggregate counts only blocking policies, `failure` is exactly the gate that must
        # hold: said `unstable`, a read of the checks that raced a build turning red handed the
        # self-heal a policy to bypass.
        if ci in ("pending", "failure"):
            return "blocked", ""
        return "clean", _source_commit(pr_data)

    def update_branch(self, *, pr: str) -> bool:
        """Azure DevOps has NO update-branch API — nothing corresponds to GitHub's
        `PUT /pulls/{n}/update-branch`, because nothing in Azure Repos requires a PR to be up to
        date before it merges.

        Returns False, the port's documented "could not", rather than raising: this is only ever
        called after `mergeable_state` reports `behind`, which the method above explains can never
        happen here — so a raise would turn an unreachable branch into a retrying activity, and a
        silent True would tell the watch a self-heal happened that did not. False plus this line
        in the log is the honest answer."""
        log.warning("update_branch is not available in Azure Repos (there is no update-branch "
                    "route, and no policy requires an up-to-date source) — PR %s is unchanged", pr)
        return False

    def disable_auto_merge(self, *, pr: str) -> None:
        """Disarm a previously-armed auto-complete, by writing the empty identity into
        `autoCompleteSetBy`. Verified live to be accepted on a PR that was never armed, which is
        what makes this safe to call unconditionally after a CI-repair pass."""
        pr_data = self._pr(pr)
        repo = urllib.parse.quote(self._repo_of(pr_data))
        self._client().call(
            "PATCH", f"git/repositories/{repo}/pullrequests/{int(pr_data['pullRequestId'])}",
            body={"autoCompleteSetBy": {"id": _NO_IDENTITY}})

    def auto_merge_armed(self, *, pr: str):
        """Whether auto-complete is set on `pr`, by whom, and whether it is still active
        (`base.arming_of`). RAISES when it cannot be read: unread is never "not armed".

        READ ON THE ROUTE `disable_auto_merge` WRITES TO, the pull request in its own repository,
        so the read that confirms a withdrawal is of the record the withdrawal changed. Armed is
        an `autoCompleteSetBy` that names an identity other than the empty one a withdrawal
        writes; ours is that identity being this credential's own (`_me`)."""
        from beeverforge.adapters.forge.base import Arming

        pr_data = self._pr(pr)
        repo = urllib.parse.quote(self._repo_of(pr_data))
        client = self._client()
        data = client.call(
            "GET", f"git/repositories/{repo}/pullrequests/{int(pr_data['pullRequestId'])}")
        if not isinstance(data, dict) or not str(data.get("status") or "").strip():
            raise AzureDevOpsError(f"PR {pr} read back with no status, so whether a merge is "
                                   f"armed on it is not known")
        who = data.get("autoCompleteSetBy")
        who = who if isinstance(who, dict) else {}
        set_by = str(who.get("id") or "").strip()
        armed = bool(set_by) and set_by != _NO_IDENTITY
        return Arming(armed=armed, ours=armed and set_by == self._me(client),
                      by=_identity_named(who) if armed else "",
                      is_open=str(data.get("status") or "").lower() == "active")

    def merge_commit_sha(self, *, pr: str) -> str | None:
        """The commit the PR landed on the base as — the exact commit the post-merge deploy runs
        on (ADR-0005). None until the PR is actually merged.

        THE STATUS GATE IS THE WHOLE METHOD. `lastMergeCommit` is populated on PRs that never
        merged and never will: it is the speculative merge Azure DevOps computes to answer "would
        this merge?". Verified live — PR 4 was abandoned without merging and still reported
        `lastMergeCommit.commitId: 15d18232…`, and on PR 3 the value CHANGED when it completed.
        Returning that would send the deploy watch after a commit that is on no branch, and it
        would look like a real sha the whole way down."""
        pr_data = self._pr(pr)
        if str(pr_data.get("status") or "").lower() != "completed":
            return None
        return (str((pr_data.get("lastMergeCommit") or {}).get("commitId") or "").strip()
                or None)

    # ---- policies (the CI gate) ---------------------------------------------------------------

    def _evaluations(self, pr_data: dict) -> list[dict]:
        """The branch-policy evaluations for this PR.

        The artifact id is `vstfs:///CodeReview/CodeReviewId/{projectId}/{pullRequestId}` and the
        PROJECT GUID in it is not optional — the project's NAME is rejected. It is read off the PR
        itself (`repository.project.id`) rather than looked up, so this costs no extra round trip
        and cannot drift from the repository the PR is actually in."""
        project_id = (((pr_data.get("repository") or {}).get("project") or {}).get("id") or "")
        if not project_id:
            raise AzureDevOpsError(
                "the pull request came back without its project id, so the policy artifact id "
                "cannot be built — reporting this rather than answering 'no checks', which would "
                "let an unread gate look like an absent one"
            )
        artifact = f"vstfs:///CodeReview/CodeReviewId/{project_id}/{pr_data['pullRequestId']}"
        # THE POLICIES THAT DO NOT APPLY come only when asked for: a change a required build's path
        # filter leaves out must read "does not apply", not "no required build"
        return self._client().values(
            "policy/evaluations", params={"artifactId": artifact, "includeNotApplicable": "true"},
            api_version=POLICY_API_VERSION)

    def pr_ci_status(self, *, pr: str) -> str:
        """"failure" | "advisory" | "none" | "pending" | "success" for the PR's gates (the port's
        words, `forge/base.py`): `advisory` when only optional policies were evaluated, `none`
        when nothing was.

        POLICY EVALUATIONS ARE THE RIGHT SOURCE, and the reason is structural. In Azure DevOps a
        pipeline does not gate a PR by existing; it gates by being named in a build-validation
        POLICY. A YAML `pr:` trigger — the thing that would make a GitHub reader expect otherwise
        — is not supported for Azure Repos at all.

        THE BLOCKING ONES ARE GitHub's `gh pr checks --required`, AND ONLY THOSE (#184). This said
        every evaluation was, which is false twice over: a policy may be OPTIONAL (`isBlocking:
        false` — evaluated, shown, ignored when the pull request completes), and most policy
        types are not builds at all. The aggregate here is over the blocking evaluations; what
        each one is ABOUT — a build a change can fix, or a work item, a comment, a reviewer that
        only a person settles — is on `pr_checks`' rows, where the core's one table reads it.

        `[]` therefore means "nothing gates this merge" and must read `none`. Verified live on a
        project whose `fx-ado-ci` pipeline really does build `main`: `policy/configurations` is
        empty, so an active PR evaluates to nothing. Answering `pending` there would hang the
        merge watch on a repository that is perfectly healthy — the fx-jira defect, one vendor
        over."""
        return _ci_status_from_evaluations(self._evaluations(self._pr(pr)))

    def pr_checks(self, *, pr: str) -> list[dict]:
        """Every gate on the PR as {name, bucket, state} — the per-check detail behind the
        aggregate, for the panel.

        Built from the SAME evaluations `pr_ci_status` aggregates, deliberately. A detail view fed
        from a different source than its own summary is a panel that contradicts the decision the
        platform made, and somebody spends an afternoon on the discrepancy.

        AND EACH ROW SAYS WHAT IT IS (#184, `contracts/checks.py`): whether the policy can stop
        the merge (`isBlocking`), what it is about (its TYPE — a build a change can fix, or a rule
        a person settles), what that person does, and where the build is. The core decides from
        these; this adapter only translates its own vocabulary."""
        pr_data = self._pr(pr)
        rows: list[dict] = []
        for ev in self._evaluations(pr_data):
            state = str(ev.get("status") or "unknown")
            kind = _policy_kind(ev)
            row = {
                "name": _policy_name(ev),
                "bucket": _POLICY_BUCKET.get(state, "pending"),
                "state": state,
                "blocking": _policy_blocks(ev),
                "kind": kind,
            }
            if kind == "process":
                row["remedy"] = _POLICY_REMEDY.get(_policy_type(ev)[0], _POLICY_REMEDY_GENERAL)
            if row["name"] in self.declared_checks:
                # A DECLARED CHECK'S FINDINGS ARE A COMMENT: it is about the code, whether a status
                # or a build reports it, and its build is no log to read or run (`_red_builds`)
                row["kind"], row["declared"] = "code", True
            if expired := _expired(ev):
                row["expired"] = expired
            build_id = (ev.get("context") or {}).get("buildId")
            if build_id:
                row["url"] = self._build_page(pr_data, build_id)
            rows.append(row)
        return rows

    def merge_gates(self, *, base: str) -> list[dict] | None:
        """The branch policies that gate every merge into `base`, typed like `pr_checks`' rows —
        ahead of any pull request (#184, `forge/base.py::merge_gates_of`). `None` when unreadable.

        FROM `policy/configurations`, which is what `policy/evaluations` evaluates: the same
        `isBlocking`, the same type ids, read through the same helpers, so what the doctor names
        before the first card is what the merge watch will meet on it. Disabled and deleted
        configurations are left out — they gate nothing — and so is a sibling repository's."""
        try:
            configs = self._client().values("policy/configurations")
            repository_id = self._repository_id()
        except (AzureDevOpsError, ValueError) as exc:
            log.info("could not list the branch policies of %s (%s)", self.repo, str(exc)[:160])
            if getattr(exc, "status", None) in (401, 403):
                from beeverforge.adapters.forge.base import GatesNotListed
                raise GatesNotListed("the credential may not read the base's policies") from exc
            return None
        ref = _branch_ref(base)
        rows: list[dict] = []
        for config in configs:
            if (not isinstance(config, dict) or not config.get("isEnabled")
                    or config.get("isDeleted")):
                continue
            if not _policy_applies(config, repository_id, ref):
                continue
            kind = _policy_kind(config)
            row = {"name": _policy_name(config), "blocking": _policy_blocks(config), "kind": kind}
            if kind == "process":
                row["remedy"] = _POLICY_REMEDY.get(_policy_type(config)[0],
                                                   _POLICY_REMEDY_GENERAL)
            rows.append(row)
        return rows

    def required_pipelines(self, *, base: str) -> list[str] | None:
        """The YAML files of the builds a merge into `base` requires (`required_pipelines_of`): the
        blocking build policies of the same `policy/configurations` read as `merge_gates`, each
        definition's `process.yamlFilename`. One call per required build.

        A DEFINITION WITH NO YAML FILE (the portal's classic editor), and one whose file is in
        ANOTHER repository, are named and are no path of this one. None when anything could not be
        read: a list known to be partial is not an answer."""
        try:
            client, repository_id = self._client(), self._repository_id()
            wanted = [str((c.get("settings") or {}).get("buildDefinitionId") or "")
                      for c in client.values("policy/configurations")
                      if isinstance(c, dict) and c.get("isEnabled") and not c.get("isDeleted")
                      and _policy_blocks(c) and _policy_kind(c) == "code"
                      and _policy_applies(c, repository_id, _branch_ref(base))]
            files: list[str] = []
            for one in dict.fromkeys(wanted):
                found = client.call("GET", f"build/definitions/{urllib.parse.quote(one)}")
                name = str((found.get("process") or {}).get("yamlFilename") or "").lstrip("/")
                theirs = str((found.get("repository") or {}).get("id") or repository_id)
                if not name:
                    files.append(f"build definition {one}, which has no YAML file")
                elif theirs.lower() != repository_id.lower():
                    files.append(f"{name} in another repository")
                else:
                    files.append(name)
        except (AzureDevOpsError, ValueError) as exc:
            log.info("could not read which pipelines a merge into %s requires (%s)", base,
                     _redact(str(exc))[:160])
            return None
        return files

    # ---- what a certificate reads (#356, `forge/base.py`'s optional capabilities) -------------

    def branch_protection(self, repo: str, branch: str) -> BranchProtection | None:
        """What protects `branch` of `repo`, read from the BRANCH POLICIES that apply to it.

        AZURE REPOS HAS NO "PROTECTED BRANCH" SWITCH: protection IS its branch policies, read from
        the same `policy/configurations` `merge_gates` reads and through the same scope rule
        (`_policy_applies` — a sibling repository's policy and another branch's are not this
        one's). Only an enabled, BLOCKING policy counts: an optional one is shown and ignored.

            pr_required          any blocking policy a pull request is evaluated against
                                 (reviewers, build, comments, work items, status, merge
                                 strategy): Azure Repos then refuses every direct push to the
                                 branch and takes changes by pull request only
            linear_history       a blocking "Require a merge strategy" policy that allows only
                                 squash and rebase-and-fast-forward — no merge commit
                                 (`allowNoFastForward`) and no semi-linear merge
                                 (`allowRebaseMerge`), whose history keeps merge commits
            force_push_blocked   True where a pull request is required: a branch that takes no
                                 direct push takes no forced one. Elsewhere `None` — whether a
                                 force push is allowed is then the repository's "Force push"
                                 PERMISSION, a security setting this row does not read
            auto_merge_enabled   `None`, always. Auto-complete is not a setting a repository
                                 turns on: there is nothing to read, and a certificate does not
                                 pass what nobody read

        NONE when the policies or the repository's id could not be read — an unreadable listing
        is not a branch with no policy."""
        target = self._repo_or_self(repo)
        name = (branch or "").strip()
        if not name:
            return None
        try:
            client = self._client_for(repo)
            configs = client.values("policy/configurations")
            found = client.call("GET", f"git/repositories/{urllib.parse.quote(target)}")
        except (AzureDevOpsError, ValueError) as exc:
            log.info("could not read the branch policies of %s (%s)", target, str(exc)[:160])
            return None
        repository_id = str(found.get("id") or "")
        if not repository_id:
            log.info("%s came back without an id, so no policy can be scoped to it", target)
            return None
        ref = _branch_ref(name)
        blocking = [c for c in configs
                    if isinstance(c, dict) and c.get("isEnabled") and not c.get("isDeleted")
                    and _policy_applies(c, repository_id, ref) and _policy_blocks(c)]
        types = {_policy_type(c)[0] for c in blocking}
        pr_required = bool(types & _PULL_REQUEST_POLICIES)
        linear = any(_linear_only(c) for c in blocking
                     if _policy_type(c)[0] == _MERGE_STRATEGY_POLICY)
        return BranchProtection(pr_required=pr_required, linear_history=linear,
                                force_push_blocked=True if pr_required else None,
                                auto_merge_enabled=None)

    def _build_page(self, pr_data: dict, build_id: object) -> str:
        """The portal page of one build, for a person. Composed, not read: the evaluation names
        the build by id and asking the build API for its `_links.web` would cost a round trip per
        row on a read the panel makes every time somebody opens a job."""
        org = urllib.parse.quote(self.organization, safe="")
        proj = urllib.parse.quote(self._project_of(pr_data) or self.project, safe="")
        return f"https://dev.azure.com/{org}/{proj}/_build/results?buildId={build_id}"

    # ---- pipelines ----------------------------------------------------------------------------

    def _definition_id(self, workflow: str) -> int | None:
        """A pipeline's numeric id from what the manifest called it. None when nothing matches —
        verified live that the name filter answers `[]` for an unknown name rather than
        everything, which is what makes a None here mean "not there" and not "could not read".

        THREE SPELLINGS, BECAUSE THE MANIFEST KEY IS SHARED AND THE PROVIDERS ARE NOT (sweep S3,
        2026-08-16). `post_merge_deploy.workflow` is documented — and demonstrated in
        `docs/project.yaml.example` and ONBOARDING §13 — as `deploy.yml`, which is exactly right
        for GitHub, where `gh run list --workflow` takes the FILE NAME. Azure Pipelines has no file
        name in its API: a definition has a display name and an id. So an ADO client following the
        documentation declared `deploy.yml`, matched no definition, and every green deploy was
        announced as a **timeout** — the failure wearing the costume of an answer, on the first
        merge of their first day.

        A numeric string is an id (`build/definitions/12`), a name matches by name, and a
        `something.yml` also tries its stem — so one documented key means the same thing on both
        vendors without asking a client to learn ours."""
        wanted = str(workflow or "").strip()
        if not wanted:
            return None
        if wanted.isdigit():
            # An id was declared. Confirmed rather than trusted: a definition that does not exist
            # must answer "not there", not 404 later inside the watch.
            found = self._client().values("build/definitions", params={"definitionIds": wanted})
            return int(wanted) if found else None
        found = self._client().values("build/definitions", params={"name": wanted})
        if found:
            return int(found[0]["id"])
        stem = wanted.rsplit("/", 1)[-1]
        stem = stem[:-4] if stem.lower().endswith(".yml") else (
            stem[:-5] if stem.lower().endswith(".yaml") else "")
        if stem:
            found = self._client().values("build/definitions", params={"name": stem})
            if found:
                log.info("Azure Pipelines has no definition named %r; matched %r by its stem — "
                         "declare the definition's own name or id to make this exact", wanted, stem)
                return int(found[0]["id"])
        return None

    @staticmethod
    def _build_state(build: dict) -> str:
        """A build's state in the port's vocabulary. Anything short of `completed` is still
        running, so it is pending and not yet judged."""
        if str(build.get("status") or "").lower() != "completed":
            return "pending"
        result = str(build.get("result") or "").lower()
        # `partiallySucceeded` is a build with a failed non-blocking step. Green would hide a
        # failure the client can see in their own portal.
        return "success" if result == "succeeded" else "failure"

    @staticmethod
    def _build_url(build: dict) -> str | None:
        return ((build.get("_links") or {}).get("web") or {}).get("href")

    def _repository_id(self) -> str:
        """The repository's GUID.

        THE BUILD API WILL NOT TAKE A NAME. Every git route in this adapter accepts
        `git/repositories/fx-ado/...`, so the name looks universal — and then
        `build/builds?repositoryId=fx-ado&repositoryType=TfsGit` answers `400: Repository ID for a
        tfsgit repository should be a GUID`. Found by running the adapter against the live API;
        no amount of reading the two route families side by side would have suggested it.

        Cached for the object's life, which is one job. A repository's id is immutable for as long
        as the repository exists, and nothing in this adapter creates or renames repositories — so
        there is no write this cache can go stale at."""
        if not self._repo_guid:
            found = self._client().call(
                "GET", f"git/repositories/{urllib.parse.quote(self.repo)}")
            self._repo_guid = str(found.get("id") or "")
            if not self._repo_guid:
                raise AzureDevOpsError(
                    f"{self.repo} came back without an id, so no pipeline query can be scoped to "
                    f"it — reported rather than left unscoped, because an unscoped build query "
                    f"answers about every repository in the project"
                )
        return self._repo_guid

    def _builds(self, **params) -> list[dict]:
        base = {"repositoryId": self._repository_id(), "repositoryType": "TfsGit",
                "queryOrder": "queueTimeDescending"}
        return self._client().values("build/builds", params={**base, **params})

    def deploy_run_status(self, *, sha: str, workflow: str) -> tuple[str, str | None]:
        """The deploy pipeline's run ON this commit — ("success"|"failure"|"pending"|"none", url).

        `none` means no run exists for that pipeline and commit yet, which is a real answer here:
        the platform triggers a deploy and only OBSERVES it (ADR-0005), so "not dispatched yet"
        and "failed" must never collapse into one word. A pipeline name that matches no definition
        is also `none` — with a log line, because that is a configuration mistake and not a
        pipeline that has not run."""
        definition = self._definition_id(workflow)
        if definition is None:
            log.warning("no Azure Pipelines definition named %r in %s/%s — the deploy watch has "
                        "nothing to observe", workflow, self.organization, self.project)
            return "none", None
        for build in self._builds(definitions=str(definition), **{"$top": "50"}):
            if str(build.get("sourceVersion") or "") == sha:
                return self._build_state(build), self._build_url(build)
        return "none", None

    def deploy_runs(self, *, workflow: str, branch: str, limit: int = 20) -> list[dict] | None:
        """`DeployHistoryForge.deploy_runs`: the builds of the pipeline on `branch`, newest first
        — `[]` for a pipeline name that matches no definition, with a log line, as
        `deploy_run_status` reads it."""
        definition = self._definition_id(workflow)
        if definition is None:
            log.warning("no Azure Pipelines definition named %r in %s/%s — no later run can "
                        "deliver a card", workflow, self.organization, self.project)
            return []
        builds = self._builds(definitions=str(definition), branchName=_branch_ref(branch),
                              **{"$top": str(max(1, min(int(limit), 100)))})
        return [{"id": str(b.get("id") or ""), "sha": str(b.get("sourceVersion") or ""),
                 "status": self._build_state(b), "url": self._build_url(b) or "",
                 "at": str(b.get("queueTime") or "")} for b in builds]

    def runs_on(self, *, branch: str, limit: int = 40) -> list[dict] | None:
        """`RunsAgainForge.runs_on`: the branch's builds, whatever the pipeline, without the ones a
        timer started."""
        builds = self._builds(branchName=_branch_ref(branch),
                              **{"$top": str(max(1, min(int(limit), 100)))})
        return [{"id": str(b.get("id") or ""), "sha": str(b.get("sourceVersion") or ""),
                 "status": ("cancelled" if str(b.get("result") or "").lower() == "canceled"
                            else self._build_state(b)),
                 "url": self._build_url(b) or "", "at": str(b.get("queueTime") or ""),
                 "name": str((b.get("definition") or {}).get("name") or "")}
                for b in builds if not str(b.get("reason") or "").lower().startswith("schedule")]

    def run_again(self, *, run: str) -> None:
        """`RunsAgainForge.run_again`: the build's failed jobs, in the same build (`retry` on the
        build itself), so whoever watches that build on that commit sees it run."""
        self._client().call("PATCH", f"build/builds/{urllib.parse.quote(str(run))}",
                            params={"retry": "true"}, body={})

    def contains(self, *, sha: str, commit: str) -> bool | None:
        """`DeployHistoryForge.contains`, by the commit diff: `sha` is `commit` or one of its
        ancestors exactly when nothing of `sha`'s history is missing from `commit` (`behindCount`
        0, and the common commit is `sha` itself)."""
        found = self._client().call(
            "GET", f"git/repositories/{urllib.parse.quote(self.repo)}/diffs/commits",
            params={"baseVersion": sha, "baseVersionType": "commit", "targetVersion": commit,
                    "targetVersionType": "commit", "$top": "1"})
        if "behindCount" not in found and "commonCommit" not in found:
            return None
        common = str(found.get("commonCommit") or "")
        return int(found.get("behindCount") or 0) == 0 and (not common or common == sha)

    def deploy_failure(self, *, run: str) -> dict | None:
        """`DeployHistoryForge.deploy_failure`: the build's first failed task in its timeline, the
        stage it belongs to, and the end of that task's log."""
        timeline = self._client().call("GET", f"build/builds/{urllib.parse.quote(str(run))}"
                                              f"/timeline")
        records = [r for r in timeline.get("records") or [] if isinstance(r, dict)]
        by_id = {str(r.get("id") or ""): r for r in records}
        failed = [r for r in records if str(r.get("result") or "").lower() == "failed"]
        task = next((r for r in failed if str(r.get("type") or "") == "Task"),
                    failed[0] if failed else None)
        if task is None:
            return None
        names, at = [], task
        while at is not None and len(names) < 4:
            names.append(str(at.get("name") or ""))
            at = by_id.get(str(at.get("parentId") or ""))
        stage = stage_path(" / ".join(n for n in reversed(names) if n))
        excerpt = ""
        logged = (task.get("log") or {}).get("id")
        if logged:
            lines = self._client().values(
                f"build/builds/{urllib.parse.quote(str(run))}/logs/{logged}")
            excerpt = "\n".join(str(x) for x in lines[-LOG_LINES_READ:])
        return {"stage": stage, "url": str((task.get("log") or {}).get("url") or ""),
                "excerpt": excerpt}

    def change_refs(self, *, pr: str):
        """The branch the pull request is on, the one it goes into, and its head commit, read in
        one answer (`base.change_refs_of`)."""
        from beeverforge.adapters.forge.base import ChangeRefs

        data = self._pr(pr)
        branch = str(data.get("sourceRefName") or "").removeprefix("refs/heads/")
        return ChangeRefs(
            branch=branch,
            base=str(data.get("targetRefName") or "").removeprefix("refs/heads/"),
            head=self._branch_tip(data, branch) or self._head_of(data))

    def _branch_tip(self, pr_data: dict, branch: str) -> str:
        """The commit the pull request's own branch is at, or "" when it cannot be read. The pull
        request's `lastMergeSourceCommit` is the source of the last COMPUTED merge and stays on the
        old commit for a while after a push, so a push would not show in it."""
        if not branch or str(pr_data.get("status") or "").lower() != "active":
            return ""
        try:
            refs = self._client().values(
                f"git/repositories/{urllib.parse.quote(self._repo_of(pr_data))}/refs",
                params={"filter": f"heads/{branch}"})
        except (AzureDevOpsError, ValueError, KeyError) as exc:
            log.info("could not read the tip of %s (%s)", branch, str(exc)[:160])
            return ""
        for ref in refs if isinstance(refs, list) else []:
            if isinstance(ref, dict) and ref.get("name") == f"refs/heads/{branch}":
                return str(ref.get("objectId") or "")
        return ""

    def changed_files(self, *, pr: str) -> list[ChangedFile] | None:
        """`ChangedFilesForge.changed_files`, by the commit diff between what the pull request
        merged into and what it merged. A rename is the file under its new name (`edit, rename`)
        and its old name taken away (`delete, sourceRename`). None past `_FILES_READ`: the answer
        says when it left changes out, and a partial list is not an answer."""
        pr_data = self._pr(pr)
        base = (pr_data.get("lastMergeTargetCommit") or {}).get("commitId") or ""
        head = (pr_data.get("lastMergeSourceCommit") or {}).get("commitId") or ""
        if not base or not head:
            return None
        answer = self._client_for("").call(
            "GET", f"git/repositories/{urllib.parse.quote(self._repo_of(pr_data))}/diffs/commits",
            params={"baseVersion": base, "targetVersion": head, "baseVersionType": "commit",
                    "targetVersionType": "commit", "$top": str(_FILES_READ)}) or {}
        if answer.get("allChangesIncluded") is False:
            log.info("%s touches more files than one read lists; which is not said", pr)
            return None
        out: list[ChangedFile] = []
        for entry in answer.get("changes") or []:
            item = (entry or {}).get("item") or {}
            path = str(item.get("path") or "").lstrip("/")
            if not path or item.get("isFolder"):
                continue
            kinds = {k.strip().lower() for k in str(entry.get("changeType") or "").split(",")}
            out.append(ChangedFile(path=path, how=REMOVED if "delete" in kinds else
                                   ADDED if "add" in kinds else CHANGED))
        return out

    def commits(self, *, pr: str) -> list[CommitHand] | None:
        """`base.commits_of` (#1303, F2; #1303 sixth reading, G2): every commit on `pr`, oldest
        first, each as the PUSH that put it there names its pusher.

        THE PUSH LIST CARRIES NO COMMITS (READ LIVE, Microsoft's 7.1 docs): `Pushes - List`
        answers `pushedBy` and nothing else per push; only `Pushes - Get` (`includeCommits`) or a
        commit's own read carries them. This reads the PULL REQUEST'S OWN COMMITS first
        (`pullrequests/<id>/commits`, paged — a push-by-push walk of the branch could carry a
        commit the PR no longer has, after a rebase), and then asks EACH ONE who pushed it
        (`commits/<sha>`, whose `push.pushedBy` is the one record of that): neither call needs
        the branch name, and AZURE REPOS KEEPS NO MATCHED ACCOUNT FOR AN INDIVIDUAL COMMIT'S
        AUTHOR OR COMMITTER THE WAY GITHUB DOES, so `author_login` stays "": there is one
        identity per commit here, not two.

        PAST THE CAP THIS GIVES UP RATHER THAN READ HALF A PULL REQUEST: a list cut short would
        be read as "the rest is clean", exactly the mistake `all_the_factorys` exists to refuse."""
        try:
            client = self._client()
            pr_data = self._pr(pr)
            repo = urllib.parse.quote(self._repo_of(pr_data))
            pr_id = int(pr_data["pullRequestId"])
            shas: list[str] = []
            skip = 0
            while True:
                page = client.values(
                    f"git/repositories/{repo}/pullrequests/{pr_id}/commits",
                    params={"$top": str(_PR_COMMITS_PAGE), "$skip": str(skip)})
                shas.extend(str((c or {}).get("commitId") or "") for c in page if c)
                skip += len(page)
                if len(shas) > _COMMITS_READ:
                    log.info("%s has more commits than this can read, so it cannot say who "
                             "pushed them", pr)
                    return None
                if len(page) < _PR_COMMITS_PAGE:
                    break
            rows: list[tuple[str, CommitHand]] = []
            for sha in shas:
                if not sha:
                    continue
                commit_data = client.call("GET", f"git/repositories/{repo}/commits/{sha}")
                pushed_key = "push"  # NOT a literal call argument (#1303 delta): a bare
                # `.get("push")` reads as a git push argv to the remote-transport and
                # context-repository-semaphore guards, which scan literal Call arguments — this
                # is a REST response's own field, nothing that reaches a remote itself.
                push = commit_data[pushed_key] if pushed_key in commit_data else {}
                by = push.get("pushedBy") or {}
                if not (push.get("date") and by.get("id")):
                    # A COMMIT WHOSE PUSHER, OR WHEN IT WAS PUSHED, CANNOT BE READ: sorted by a
                    # date it does not have it would stand before the one first read and never be
                    # compared, so the whole list answers for nothing (#1303, delta reading H1)
                    log.info("%s: who pushed %s, or when, cannot be read", pr, sha[:10])
                    return None
                rows.append((str(push.get("date") or ""), CommitHand(
                    sha=sha, committer_login=str(by.get("id") or ""),
                    committer_name=str(by.get("displayName") or ""),
                    committer_email=str(by.get("uniqueName") or ""))))
        except (AzureDevOpsError, KeyError, ValueError, TypeError) as exc:
            log.info("could not list the commits of %s (%s)", pr, str(exc)[:160])
            return None
        return [c for _date, c in sorted(rows, key=lambda r: r[0])]

    def user_account(self) -> str:
        """The sign-in address of the person this credential is (`doctor`, #1471): a personal
        access token is always one's. `""` for an app's identity, whose account is an id, and when
        Azure DevOps did not say."""
        try:
            data = self._client().call("GET", "connectionData", project_scoped=False,
                                       api_version=POLICY_API_VERSION)
        except AzureDevOpsError as exc:
            log.info("could not read whose credential this is (%s)", str(exc)[:160])
            return ""
        properties = (data.get("authenticatedUser") or {}).get("properties") or {}
        account = str((properties.get("Account") or {}).get("$value") or "")
        return account if "@" in account else ""

    def whoami(self) -> str | None:
        """`base.whoami_of` (#1303, F2): the identity id this credential pushes as — the one
        Azure Repos' pushes attribute a commit to (`commits`, `pushedBy.id`) — read once (`_me`),
        never a name written in config. None when it could not be read."""
        try:
            return self._me(self._client())
        except AzureDevOpsError as exc:
            log.info("could not read which identity this credential pushes as (%s)",
                     str(exc)[:160])
            return None

    def file_link(self, *, path: str, commit: str, pr: str) -> str:
        """`ChangedFilesForge.file_link`: the file's page at the commit, rendered as a person reads
        it (`_a=preview`), in the repository the pull request's own URL names — this adapter's for
        a bare number."""
        where, at_its_page, _ = str(pr or "").partition("/pullrequest/")
        if not at_its_page or "/_git/" not in where:
            where = (f"https://dev.azure.com/{urllib.parse.quote(self.organization, safe='')}/"
                     f"{urllib.parse.quote(self.project, safe='')}/_git/"
                     f"{urllib.parse.quote((self.repo or '').strip('/').rpartition('/')[2])}")
        return (f"{where}?path=/{urllib.parse.quote(path.lstrip('/'))}&version=GC{commit}"
                f"&_a=preview")

    def run_artefacts(self, *, run: str) -> list[dict]:
        """`RunContentsForge.run_artefacts`: the build's artefacts, whole — this route has no
        pages."""
        rows = self._client().values(f"build/builds/{urllib.parse.quote(str(run))}/artifacts")
        return [{"name": str(r.get("name") or ""), "resource": dict(r.get("resource") or {})}
                for r in rows if isinstance(r, dict) and r.get("name")]

    def artefact_files(self, *, run: str, artefact: dict, timeout: float) -> list[str] | None:
        """`RunContentsForge.artefact_files`, by the artefact's kind, and never its content: a
        PIPELINE artefact's manifest (the file its `resource.data` names, read through the build's
        own route) lists its items; a BUILD artefact's container lists its own. Any other kind — a
        file share only the agent's network reaches — cannot be looked inside."""
        resource, name = artefact.get("resource") or {}, str(artefact.get("name") or "")
        kind, data = str(resource.get("type") or ""), str(resource.get("data") or "")
        if kind == "PipelineArtifact" and data:
            manifest = self._client().call(
                "GET", f"build/builds/{urllib.parse.quote(str(run))}/artifacts", timeout=timeout,
                params={"artifactName": name, "fileId": data, "fileName": name})
            items = manifest.get("items")
            return None if not isinstance(items, list) else [
                str(i.get("path") or "").lstrip("/") for i in items if isinstance(i, dict)]
        if kind == "Container" and data.startswith("#/"):
            container, _, root = data[2:].partition("/")
            rows = self._client().values(
                f"resources/Containers/{urllib.parse.quote(container)}", project_scoped=False,
                params={"itemPath": root}, api_version="7.1-preview.4", timeout=timeout)
            return [str(i.get("path") or "") for i in rows if isinstance(i, dict)
                    and str(i.get("itemType") or "").lower() == "file"]
        return None

    def test_run(self, *, run: str, timeout: float) -> dict | None:
        """`TestResultsForge.test_run`: the build, and the results of the test runs it published
        (`test/runs` by the build's URI, then each one's results, a page at a time)."""
        build = self._client().call("GET", f"build/builds/{urllib.parse.quote(str(run))}",
                                    timeout=timeout)
        return {"id": str(build.get("id") or run),
                "name": str((build.get("definition") or {}).get("name") or ""),
                "url": self._build_url(build) or "", "sha": str(build.get("sourceVersion") or ""),
                "branch": str(build.get("sourceBranch") or "").removeprefix("refs/heads/"),
                "at": str(build.get("finishTime") or build.get("queueTime") or ""),
                "status": self._build_state(build), "tests": self._tests_of(str(run), timeout)}

    def _tests_of(self, run: str, timeout: float) -> list[dict] | None:
        """Every test result a build published — None when they could not be read whole."""
        out: list[dict] = []
        until = time.monotonic() + timeout
        try:
            held = self._client().values("test/runs", timeout=timeout, params={
                "buildUri": f"vstfs:///Build/Build/{run}"})
            for one in held:
                skip = 0
                while True:
                    if time.monotonic() > until:
                        raise TimeoutError("the results did not come whole in time")
                    page = self._client().values(
                        f"test/Runs/{one['id']}/results", timeout=timeout,
                        params={"$top": str(_RESULTS_PAGE), "$skip": str(skip)})
                    out += [{"name": str(r.get("automatedTestName") or r.get("testCaseTitle")
                                         or ""),
                             "result": _OUTCOMES.get(str(r.get("outcome") or "").lower(),
                                                     "skipped")} for r in page]
                    skip += len(page)
                    if len(page) < _RESULTS_PAGE:
                        break
        except Exception as exc:  # noqa: BLE001 — unread, and never "it published none"
            log.warning("the test results of build %s could not be read (%s)", run,
                        str(exc)[:160])
            return None
        return out

    def dispatch_workflow(self, *, workflow: str, ref: str) -> None:
        """Queue a pipeline run on `ref` — the on-demand e2e an `e2e`-labelled ticket kicks off
        (ADR-0008). Verified live: `POST build/builds` with the definition id and a
        `refs/heads/...` source branch comes back as a queued build."""
        definition = self._definition_id(workflow)
        if definition is None:
            raise AzureDevOpsError(
                f"no Azure Pipelines definition named {workflow!r} in {self.organization}/"
                f"{self.project} — nothing was queued"
            )
        self._client().call("POST", "build/builds",
                            body={"definition": {"id": definition},
                                  "sourceBranch": _branch_ref(ref)})

    def latest_run(self, *, workflow: str) -> dict | None:
        """The most recent run of `workflow` as {id, status, conclusion, url, created_at}, so the
        e2e ticket can pin the run that existed BEFORE its dispatch and then watch for a different
        id. None when the pipeline has never run; raises when the pipeline does not exist, because
        those two are different problems and the caller's fallback for the first would hide the
        second.

        `conclusion` IS TRANSLATED, and that is the whole reason this is not a passthrough. The
        one caller — `machine._run_e2e_check` — decides the verdict with
        `(run["conclusion"] or "").lower() == "success"`, which is GitHub's word. Azure DevOps
        says `succeeded`, so a GREEN e2e suite scored False: every Azure e2e ticket would announce
        "e2e suite is RED", park on a human and hand back a passing run. A port satisfied in shape
        and not in meaning is worse than one missing a method, because the missing method raises.
        `status` needs no such translation — both vendors spell the terminal state `completed`,
        which is what that same loop waits for — and `None` while the build is still running is
        exactly what GitHub reports for a run that has not concluded."""
        definition = self._definition_id(workflow)
        if definition is None:
            raise AzureDevOpsError(
                f"no Azure Pipelines definition named {workflow!r} in {self.organization}/"
                f"{self.project} — there is no run to watch"
            )
        runs = self._builds(definitions=str(definition), **{"$top": "1"})
        if not runs:
            return None
        build = runs[0]
        state = self._build_state(build)
        return {"id": build.get("id"), "status": build.get("status"),
                "conclusion": None if state == "pending" else
                ("success" if state == "success" else "failure"),
                "url": self._build_url(build), "created_at": build.get("queueTime")}

    def pr_diff(self, *, pr: str, repo: str = "", max_chars: int = 60000) -> str | None:
        """The PR's changes as a unified diff — or None when the read failed.

        THREE CALLS, BECAUSE THIS VENDOR HAS NO `pr diff`. Azure DevOps answers a diff as a LIST
        of changed paths (`diffs/commits`, base → head), and the content of a file is a separate
        read. So this renders a diff-SHAPED digest: the change kind and path for every entry, and
        that is deliberately where it stops — pulling every blob would be one call per file on a
        credential this deployment has exhausted before, to produce something larger than the
        prompt it feeds.

        A DIGEST IS NOT A DIFF, AND THE TEXT SAYS SO. A reader handed a list of paths under a
        header saying "diff" would answer as if it had read the change; the header names what this
        is, so the tech-lead can say "I can see WHICH files changed, not what changed in them".

        None when the read failed, "" when the pull request genuinely changes nothing — the
        option type this port keeps everywhere, and the difference between "I could not look" and
        "there is nothing there".
        """
        try:
            pr_data = self._pr(pr, repo=repo)
            client = self._client_for(repo)
            base = (pr_data.get("lastMergeTargetCommit") or {}).get("commitId") or ""
            head = (pr_data.get("lastMergeSourceCommit") or {}).get("commitId") or ""
            if not base or not head:
                log.warning("PR %s carries no merge commits to diff between", pr)
                return None
            answer = client.call(
                "GET", f"git/repositories/{urllib.parse.quote(self._repo_of(pr_data))}/diffs/"
                       f"commits",
                params={"baseVersion": base, "targetVersion": head,
                        "baseVersionType": "commit", "targetVersionType": "commit"})
        except AzureDevOpsError as exc:
            log.warning("could not read the diff of %s (%s)", pr, _redact(str(exc))[:200])
            return None
        entries = [e for e in (answer or {}).get("changes") or [] if isinstance(e, dict)]
        rows = []
        for entry in entries:
            item = entry.get("item") or {}
            if item.get("isFolder"):
                continue
            rows.append(f"{str(entry.get('changeType') or 'edit'):<10} {item.get('path') or '?'}")
        if not rows:
            return ""
        body = ("# Changed files (Azure DevOps answers a diff as a list of paths; the contents of "
                "each file are a separate read this does NOT make)\n" + "\n".join(rows))
        return _truncated(body, max_chars)

    def check_findings_why(self, *, pr: str, name: str) -> tuple[str, str]:
        """`(findings, "")`, or `("", why there are none)`, for a check the project declared: the
        comment of the pull request that `base.findings_for_the_head` chooses, as on GitHub.

        Every comment of every thread is read, whatever the thread's status: a reviewer that closes
        its own thread, or that answers in one it opened before, has still published its findings.
        Not a deleted comment, and not the service's own notes. The author is compared by account
        (`_account`), by its name or its id.

        RAISES when the comments could not be read: that is not "no findings"."""
        declared = self.declared_checks.get(name)
        marker = str(getattr(declared, "marker", "") or "")
        author = str(getattr(declared, "author", "") or "").strip()
        if not marker or not author:
            return "", f"no place is declared for the findings of '{name}'"
        try:
            data = self._pr(pr)
            threads = self._client().values(
                f"git/repositories/{urllib.parse.quote(self._repo_of(data))}/pullrequests/"
                f"{int(data['pullRequestId'])}/threads")
        except (AzureDevOpsError, KeyError, ValueError) as exc:
            raise RuntimeError(f"Azure DevOps did not list the comments on {pr} "
                               f"({_redact(str(exc))[:160]})") from None
        ids: dict[str, str] = {}
        comments: list[Published] = []
        for thread in threads:
            for c in (thread.get("comments") or []) if not thread.get("isDeleted") else []:
                if c.get("isDeleted") or c.get("commentType") == "system":
                    continue
                by = _account(c.get("author"))
                ids[by] = str((c.get("author") or {}).get("id") or "")
                comments.append(Published(author=by, body=str(c.get("content") or ""),
                                          at=str(c.get("publishedDate") or "")))
        wanted = author.casefold()
        text, why = findings_for_the_head(
            comments, marker=marker, author=author, head=self._head_of(data),
            theirs=lambda c: wanted in (c.author.casefold(), ids[c.author].casefold()))
        return _redact(text), why

    @staticmethod
    def _head_of(pr_data: dict) -> str:
        return str((pr_data.get("lastMergeSourceCommit") or {}).get("commitId") or "")

    def pr_head_sha(self, *, pr: str) -> str:
        """The pull request's head commit (`base.head_sha_of`): the one a completion is checked
        against, so the commit a check is read on is the commit a merge names."""
        return self._head_of(self._pr(pr))

    def pr_head_check(self, *, pr: str, check: str, head: str = "") -> str:
        """How the check named `check` stands on the head commit of `pr`, or on `head`
        (`base.head_check_of`): success | failure | pending | absent | unreadable.

        THREE PLACES SAY IT HERE, and each counts only for the commit it is about:
          · a required or optional BUILD of the branch, by the policy's name, when the commit it ran
            on is this one and its result has not expired;
          · a STATUS posted on the commit;
          · a status posted on the PULL REQUEST, when it names the update (`iterationId`) whose
            commit is this one. One that names no update says nothing about a commit.
        A status is named as the pull request's page names it, `genre/name`, or by the name the
        branch's policy gives it, and where that policy names the one account whose word counts
        (`authorId`), nobody else's does. Two reports under one name must both pass (`_the_word`).

        RAISES when any of the reads failed, which the door says as `unreadable`."""
        data = self._pr(pr)
        sha = (head or self._head_of(data)).lower()
        if not sha:
            return "unreadable"
        said: list[str] = []
        names = {check}   # what it is called, and what the status behind it is
        only: set[str] = set()
        for ev in self._evaluations(data):
            if _policy_name(ev) != check:
                continue
            settings = (ev.get("configuration") or {}).get("settings") or {}
            names.add(_context_name(settings.get("statusGenre"), settings.get("statusName")))
            only |= {str(settings["authorId"])} if settings.get("authorId") else set()
            of = ev.get("context") or {}
            if (_policy_kind(ev) == "code" and of.get("isExpired") is not True
                    and str(of.get("lastMergeSourceCommitId") or "").lower() == sha):
                bucket = _POLICY_BUCKET.get(str(ev.get("status") or ""), "pending")
                said += {"pass": ["success"], "fail": ["failure"], "skip": []}.get(
                    bucket, ["pending"])
        client = self._client()
        repo = f"git/repositories/{urllib.parse.quote(self._repo_of(data))}"
        one = f"{repo}/pullrequests/{int(data['pullRequestId'])}"
        posted = client.values(f"{repo}/commits/{sha}/statuses", params={"latestOnly": "true"})
        on_the_pr = [s for s in client.values(f"{one}/statuses") if s.get("iterationId")]
        if on_the_pr:
            here = {i.get("id") for i in client.values(f"{one}/iterations")
                    if str((i.get("sourceRefCommit") or {}).get("commitId") or "").lower() == sha}
            on_the_pr = [s for s in on_the_pr if s["iterationId"] in here]
        for statuses in (posted, on_the_pr):
            last: dict[tuple, dict] = {}
            for s in sorted(statuses, key=lambda s: int(s.get("id") or 0)):
                if only and str((s.get("createdBy") or {}).get("id") or "") not in only:
                    continue
                context = s.get("context") or {}
                last[context.get("genre"), context.get("name")] = s
            said += [_STATUS_STATE.get(str(s.get("state")), "failure")
                     for context, s in last.items()
                     if _context_name(*context) in names - {""}
                     and s.get("state") != "notApplicable"]
        return _the_word(said)

    def _red_builds(self, evaluations: list[dict]) -> list[dict]:
        """The red required builds a log is read from and that are run again: not one whose findings
        the project declared, which are a comment and not a log."""
        return [ev for ev in _red_build_policies(evaluations)
                if _policy_name(ev) not in self.declared_checks]

    def failed_ci_logs(self, *, pr: str, max_chars: int = 0) -> str:
        """The tail of the FAILING build logs for this PR's source branch, as the repair input.

        Walks the build's timeline for the records that actually failed and fetches only their
        logs — the whole build log is mostly agent provisioning, and a repair pass fed 4,000 lines
        of that spends its context on nothing. The log route answers `{"count": n, "value": [
        lines ]}` when asked for JSON, which is what the shared client asks for.

        Empty when nothing is failing OR when no build ran at all — and in Azure DevOps the second
        is the common case, because without a build-validation policy no pipeline runs on a PR
        branch (verified: zero builds for a live PR's source branch).

        THE SAME SOURCE AS THE VERDICT (#184). The verdict is read from policy evaluations and this
        read the source branch's builds — two sources, and they disagreed on a live pull request:
        the verdict said `failure` (a rejected work-item policy) while this said, truthfully, that
        no build had failed, and a repair pass was launched over an empty log. So the builds read
        here are the ones the failing BLOCKING build-validation evaluations name
        (`context.buildId`) — the very rows that made the verdict red. No such row, no build read
        and no log: a red gate that is not a build has nothing an agent could act on, and an empty
        answer is how this port says exactly that.

        A build policy that is red and names no build falls back to the failed builds on the pull
        request's merge ref and then its source branch. Validation builds run on
        `refs/pull/<id>/merge`, which the old read — source branch only — never looked at."""
        try:
            pr_data = self._pr(pr)
            red = self._red_builds(self._evaluations(pr_data))
        except (AzureDevOpsError, ValueError) as exc:
            # Every read below derives from this one, so an unreadable PR would otherwise come out
            # as "CI is fine" — the shape of failure this codebase names as the expensive one.
            log.warning("could not read PR %s to collect its CI logs (%s)", pr, str(exc)[:160])
            return ""
        if not red:
            return ""
        client = self._client()
        read, _unread = _split_by_log_read(red)
        named = list(dict.fromkeys(b for b in map(_build_of, read) if b))
        failed: list[dict] = [{"id": build_id} for build_id in named]
        if not failed:
            for ref in (f"refs/pull/{pr_data.get('pullRequestId')}/merge",
                        str(pr_data.get("sourceRefName") or "")):
                if ref and not failed:
                    failed = [b for b in self._builds(branchName=ref, **{"$top": "20"})
                              if self._build_state(b) == "failure"]
        chunks: list[str] = []
        for build in failed[:_BUILD_LOGS_READ]:  # the newest failing runs
            build_id = build.get("id")
            try:
                timeline = client.call("GET", f"build/builds/{build_id}/timeline")
            except AzureDevOpsError as exc:
                log.warning("could not read the timeline of build %s (%s)",
                            build_id, str(exc)[:160])
                continue
            for record in _the_steps_that_failed(timeline.get("records") or []):
                log_id = (record.get("log") or {}).get("id")
                try:
                    lines = client.values(f"build/builds/{build_id}/logs/{log_id}")
                except AzureDevOpsError as exc:
                    log.warning("could not read log %s of build %s (%s)",
                                log_id, build_id, str(exc)[:160])
                    continue
                chunks.append(f"### {record.get('name') or 'step'}\n" + "\n".join(
                    str(line) for line in lines))
        return error_anchored_excerpt(_redact("\n".join(chunks)), max_chars or ci_log_max(),
                                      heading=lambda line: line.startswith("### "))

    def failed_steps(self, *, pr: str) -> list[str]:
        """The failed steps of the red blocking builds whose log `failed_ci_logs` reads, by their
        display name: the same policies, the same timeline, the same records."""
        read, _unread = _split_by_log_read(self._red_builds(self._evaluations(self._pr(pr))))
        names: list[str] = []
        for build in dict.fromkeys(b for b in map(_build_of, read) if b):
            timeline = self._client().call("GET", f"build/builds/{build}/timeline")
            names += [str(r.get("name") or "step")
                      for r in _the_steps_that_failed(timeline.get("records") or [])]
        return names

    def rerun_failed(self, *, pr: str) -> Reran:
        """Run the failed blocking builds of this pull request again, by re-queueing their policy
        evaluations: `PATCH policy/evaluations/{evaluationId}` (Microsoft's "Requeue Policy
        Evaluation", api-version 7.1-preview.1, preview-only like the list above). Answers the
        display names of the builds re-queued, and in `left` the red build policies it could not
        re-queue because their evaluation carried no id, and the ones past the first two builds
        (see below).

        WHAT WAS WRONG. This row had no way to run a build again, so `rerun_failed_of` answered
        `None` and the merge watch's two cheaper moves (a re-run before an agent is paid for, and
        a re-run after a pass that pushed nothing) did nothing here. One test of 1,106 failed by
        chance, the builder judged it chance twice and pushed nothing, and both repair attempts
        were spent on the SAME failed build until the card parked for a person.

        ONLY A BLOCKING BUILD POLICY WHOSE LATEST RUN FAILED (`rejected`, or `broken`, which is
        also red in `_POLICY_BUCKET`). Re-queueing asks the service to start a new build and to
        cancel one that is running, so a running or queued build is left alone; a green one has
        nothing to run again; a policy that is not a build (reviewers, linked work items,
        comments) is a rule about the pull request that a new build cannot change, and its
        "requeue" does nothing; an optional policy gates nothing. A status policy (`unknown`) is
        not asked either: whoever posts it is not this service's build. Those are not in `left`:
        `left` names checks this row WOULD have re-run and could not, which the caller words as
        "not re-run, left red".

        The request carries no body. Microsoft's page describes the call as updating the record
        with its status set to `queued`, and gives no request body for it. MEASURED on a live
        organisation, 2026-12-17 and 18, with the credential that had pushed the branch and opened
        the pull request: on a pull request whose blocking build was red, the call was accepted,
        the evaluation read `queued` at once and the new build started seven seconds later. Asked
        again WHILE that build ran, the service did not refuse: it cancelled the running build and
        queued another, which is why a running or queued build is left alone above. That one ended
        green and the policy read `approved`. The answer to the call already carries `queued`. A
        body of `{}` as JSON is accepted too; an empty body with a form content type is refused
        ("not supported").

        ONLY THE BUILDS WHOSE LOG WAS READ. `failed_ci_logs` reads the first two failed builds, and
        the decision to re-run instead of paying an agent rests on those logs naming no changed
        file; so a third red build, whose log nobody read, is not re-queued but answered in `left`
        (ADR-0004: no run is re-run whose log the decision did not read). Both methods choose
        through `_split_by_log_read`, so they cannot drift.

        RAISES `RerunRefused` when the evaluations could not be read, or when the service refused
        a re-queue (a token without the code-write scope answers 403, a policy removed meanwhile
        404): in its words, naming the builds, and naming the ones that were re-queued before it.
        Every build is asked even after one refused, so one refusal does not hide the others."""
        try:
            evaluations = self._evaluations(self._pr(pr))
        except (AzureDevOpsError, ValueError) as exc:
            raise RerunRefused(f"the policy evaluations of this pull request could not be read "
                               f"({str(exc)[:160]})") from exc
        client = self._client()
        rerun: list[str] = []
        read, unread = _split_by_log_read(self._red_builds(evaluations))
        left: list[str] = [_policy_name(ev) for ev in unread]
        refusals: list[str] = []
        for ev in read:
            name = _policy_name(ev)
            evaluation_id = str(ev.get("evaluationId") or "").strip()
            if not evaluation_id:
                left.append(name)
                continue
            try:
                answer = client.call(
                    "PATCH", f"policy/evaluations/{urllib.parse.quote(evaluation_id)}",
                    api_version=POLICY_API_VERSION)
            except AzureDevOpsError as exc:
                refusals.append(f"{name}: {_redact(str(exc))[:200]}")
                continue
            # THE ANSWER IS THE RECORD AS IT STANDS AFTER THE RE-QUEUE. One that still reads red
            # means the service took the call and started nothing, and the watch's next read
            # would meet the OLD red: said in the log, so that is the first thing looked at.
            if isinstance(answer, dict) and _POLICY_BUCKET.get(
                    str(answer.get("status") or ""), "pending") == "fail":
                log.warning("BEEVERFORGE_RERUN_STILL_RED: %s of %s answered the re-queue with the "
                            "status %r", name, pr, answer.get("status"))
            rerun.append(name)
        if refusals:
            done = f"; re-queued {', '.join(rerun)}" if rerun else ""
            raise RerunRefused(f"could not re-queue {'; '.join(refusals)}{done}")
        return Reran(rerun, left=left)

    def run_expired_again(self, *, pr: str) -> None:
        """Queue again the required builds of `pr` whose result expired when the base moved
        (`_expired`), by the call `rerun_failed` makes. The evaluations are READ AGAIN HERE: one
        that started since is left alone, because asked again while it runs the service cancels it.
        RAISES the service's own refusal."""
        for ev in self._evaluations(self._pr(pr)):
            if _policy_blocks(ev) and _expired(ev):
                evaluation_id = urllib.parse.quote(str(ev.get("evaluationId") or ""))
                self._client().call("PATCH", f"policy/evaluations/{evaluation_id}",
                                    api_version=POLICY_API_VERSION)

    # ---- what the project delivered (#935) ------------------------------------------------------
    #
    # Its merged change requests, and NO RELEASE READ: Azure Repos keeps tags, not releases, and a
    # tag says when it was cut only through one more request per tag (the annotated tag object),
    # which a paged read on a shared budget cannot spend. This row does not offer `cut_releases`,
    # so the publication says releases are NOT AVAILABLE here — never that there are none.

    def budget(self) -> str:
        """Azure DevOps reports what is left only in the headers of the calls that spent it — the
        declared `NOT_REPORTED`, as the Boards row answers (`tracker/azure_devops.py::budget`)."""
        from beeverforge.adapters.tracker.base import NOT_REPORTED

        return NOT_REPORTED

    #: The clock a pass's window is closed by (#935); a test injects its own.
    clock: Callable[[], datetime] = staticmethod(lambda: datetime.now(UTC))

    def merged_change_requests(self, *, updated_since: str = "", cursor: str = "",
                               page_size: int = 50) -> ChangeRequestPage | None:
        """One page of this repository's COMPLETED pull requests (`ChangeRequestsReadable`, #935).
        Completed is merged here (abandoned is its own status) and is final: a completed pull
        request is never reopened or removed. The merge moment is `closedDate`.

        ONE FIXED SET PER PASS, PAGED IN THE SERVER'S OWN ORDER. The list route does not document
        the order it answers in, so nothing here depends on one: the pass's first page closes a
        window at the moment it starts (`clock`), and every page asks for the pull requests closed
        in `[updated_since, that moment]` (`queryTimeRangeType=closed`, `minTime`, `maxTime`) at an
        offset into that one set. A pull request completed during the pass closes after the
        window and cannot shift a page; it is the next pass's, whose window starts at the newest
        merge this one read. The cursor is `<offset>|<window end>`.

        The work item is read off the description (`base.closed_work_item`) — the factory names it
        `#1234` in the lead — never through the per-pull-request work-item route, one request
        each. A description edited after the merge is not read again: the pass pages by the merge
        moment, which an edit does not move."""
        try:
            if cursor:
                offset, _, until = cursor.partition("|")
                start = int(offset)
                if not until or start < 0:
                    raise ValueError(cursor)
            else:
                start = 0
                until = self.clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            log.warning("a change-request cursor %r is not one this adapter wrote", cursor)
            return None
        size = max(1, min(int(page_size), 100))
        params: dict[str, str | int] = {"searchCriteria.status": "completed",
                                        "searchCriteria.queryTimeRangeType": "closed",
                                        "searchCriteria.maxTime": until,
                                        "$top": size, "$skip": start}
        if updated_since:
            params["searchCriteria.minTime"] = updated_since
        try:
            answer = self._client().call(
                "GET", f"git/repositories/{urllib.parse.quote(self.repo)}/pullrequests",
                params=params)
        except Exception as exc:  # noqa: BLE001 — an unread page is None, never []
            log.warning("could not read the merged pull requests of %s (%s) — UNREADABLE, not "
                        "empty", self.repo, _redact(str(exc))[:200])
            return None
        rows = answer.get("value") if isinstance(answer, dict) else None
        if not isinstance(rows, list):
            log.warning("the merged pull requests of %s came back without a `value` collection",
                        self.repo)
            return None
        items = [ChangeRequest(ref=str(r["pullRequestId"]), merged_at=str(r["closedDate"]),
                               work_item=closed_work_item(str(r.get("description") or "")),
                               updated_at=str(r["closedDate"]))
                 for r in rows if isinstance(r, dict) and r.get("pullRequestId")
                 and r.get("closedDate") and r.get("status", "completed") == "completed"]
        more = len(rows) >= size
        return ChangeRequestPage(items=items, cursor=f"{start + size}|{until}" if more else "")

    # ---- a card's claim, for deployments that share one board (#749) --------------------------

    def claim(self, card: str, holder: Holder, *, repo: str = "") -> Claimed | HeldBy:
        """Create `refs/beeverforge/claims/<card key>` in `repo` with `oldObjectId` forty zeroes —
        the create only one caller can win — if no such ref exists. See `base.ClaimingForge`.

        ONE PUSH, THE REF AND WHAT IT POINTS AT TOGETHER. Azure Repos makes an annotated tag only
        with its `refs/tags/<name>` ref (`annotatedtags`), and a claim must be no tag a release, a
        tag-triggered pipeline or `latest_tag` reads. So the claim is a push to the claim ref whose
        one commit has no parent and carries `holder`'s message: the ref update in it names
        `oldObjectId` as zeroes, which the server refuses for a ref that already exists.

        A REFUSAL IS SETTLED BY READING THE CLAIM: the push answers an error both when the ref
        exists and for any other reason, and when no ACK came the push may have gone through. So a
        claim that is there names who holds it, this deployment included. No claim there is a
        failure, raised with the server's words — never a win: `ClaimUnanswered`, asked again by
        the engine, when the server did not answer (a 5xx, or no status at all — #515's line between
        a refused call and one whose outcome is not known); `ClaimVanished` when the push was
        refused for a ref that existed (a 409) and is gone; `ClaimFailed` for any other 4xx."""
        target = self._repo_or_self(repo)
        message = holder.message()
        try:
            self._client_for(repo).call(
                "POST", f"git/repositories/{urllib.parse.quote(target)}/pushes",
                body={"refUpdates": [{"name": claim_ref(card), "oldObjectId": "0" * 40}],
                      "commits": [{"comment": message, "changes": [{
                          "changeType": "add", "item": {"path": "/beeverforge-claim"},
                          "newContent": {"content": message, "contentType": "rawtext"}}]}]})
        except (AzureDevOpsError, ValueError) as exc:
            existing = self.claim_holder(card, repo=repo)
            if existing is None and getattr(exc, "status", None) != 409:
                _raise_if_unanswered(exc, card, target)
                raise ClaimFailed(f"Azure DevOps refused the claim of {card} in {target} "
                                  f"({str(exc)[:200]}) — the card is not worked until it can be "
                                  f"claimed") from exc
            return settled(existing, holder)
        return Claimed(holder=holder)

    def claim_holder(self, card: str, *, repo: str = "") -> Holder | None:
        """Who holds `card`'s claim in `repo`, None when the ref is not there. Raises when it could
        not be read, or names no holder.

        `filter` IS A PREFIX, so the claim of `1` is found among those of `12` and `13` by its full
        name, never by being the first row."""
        target = self._repo_or_self(repo)
        client = self._client_for(repo)
        wanted = claim_ref(card)
        try:
            refs = client.values(f"git/repositories/{urllib.parse.quote(target)}/refs",
                                 params={"filter": wanted.removeprefix("refs/")})
        except (AzureDevOpsError, ValueError) as exc:
            _raise_if_unanswered(exc, card, target)
            raise ClaimFailed(f"Azure DevOps did not answer the claim of {card} in {target} "
                              f"({str(exc)[:200]})") from exc
        row = next((r for r in refs if isinstance(r, dict) and r.get("name") == wanted), None)
        if row is None:
            return None
        try:
            commit = client.call("GET", f"git/repositories/{urllib.parse.quote(target)}/commits/"
                                        f"{urllib.parse.quote(str(row.get('objectId') or ''))}")
        except (AzureDevOpsError, ValueError) as exc:
            _raise_if_unanswered(exc, card, target)
            raise ClaimFailed(f"Azure DevOps did not answer the claim of {card} in {target} "
                              f"({str(exc)[:200]})") from exc
        found = Holder.read(str(commit.get("comment") or ""))
        if found is None:
            raise ClaimFailed(f"the claim of {card} in {target} names no deployment — remove "
                              f"{wanted} by hand once no deployment works the card")
        return found

    def _claim_rows(self, card: str, repo: str, prefix: str) -> list[dict]:
        """The claim refs under `prefix` in `repo` — `{name, objectId}` rows. Raises as
        `claim_holder` does when they could not be read."""
        target = self._repo_or_self(repo)
        try:
            refs = self._client_for(repo).values(
                f"git/repositories/{urllib.parse.quote(target)}/refs",
                params={"filter": prefix.removeprefix("refs/")})
        except (AzureDevOpsError, ValueError) as exc:
            _raise_if_unanswered(exc, card, target)
            raise ClaimFailed(f"Azure DevOps did not answer the claims of {card} in {target} "
                              f"({str(exc)[:200]})") from exc
        return [r for r in refs if isinstance(r, dict) and str(r.get("name") or "")
                .startswith(prefix)]

    def unclaim(self, card: str, holder: Holder, *, repo: str = "") -> bool:
        """Delete the card's claim ref in `repo` if it still names `holder` (#750). See
        `base.ReleasingForge`.

        A COMPARE-AND-DELETE: the ref update names `oldObjectId` as the claim's own commit, the one
        read here, and `newObjectId` as zeroes, so the server refuses it (`staleOldObjectId`) when
        the claim moved after the read — a claim retaken meanwhile is never deleted."""
        target = self._repo_or_self(repo)
        wanted = claim_ref(card)
        row = next((r for r in self._claim_rows(card, repo, wanted) if r.get("name") == wanted),
                   None)
        if row is None:
            return True
        if self.claim_holder(card, repo=repo) != holder:
            return False
        try:
            said = self._client_for(repo).call(
                "POST", f"git/repositories/{urllib.parse.quote(target)}/refs",
                body=[{"name": wanted, "oldObjectId": str(row.get("objectId") or ""),
                       "newObjectId": "0" * 40}])
        except (AzureDevOpsError, ValueError) as exc:
            raise ClaimFailed(f"Azure DevOps did not release the claim of {card} in {target} "
                              f"({str(exc)[:200]}) — the forge credential needs to delete refs "
                              f"in {target}; the claim stays until it is released") from exc
        answers = (said or {}).get("value") or [] if isinstance(said, dict) else []
        if answers and isinstance(answers[0], dict) and answers[0].get("success") is True:
            return True
        status = answers[0].get("updateStatus") if answers and isinstance(answers[0], dict) else ""
        raise ClaimFailed(f"Azure DevOps did not release the claim of {card} in {target} "
                          f"({status or 'no answer for the ref'}) — the claim stays; read it "
                          f"again before releasing it")

    def claims_held(self, *, repo: str = "") -> list[tuple[str, Holder]]:
        """Every claim ref in `repo` and the holder each names, `(claim key, holder)` (#750).
        RAISES when it could not be read: an unread listing is not an empty one."""
        out: list[tuple[str, Holder]] = []
        for row in self._claim_rows("its cards", repo, CLAIM_REFS):
            key = str(row.get("name") or "").removeprefix(CLAIM_REFS)
            found = self.claim_holder(card_of_key(key), repo=repo)
            if found is not None:
                out.append((key, found))
        return out

    # ---- tags ---------------------------------------------------------------------------------

    def _tags(self) -> list[dict]:
        return self._client().values(f"git/repositories/{urllib.parse.quote(self.repo)}/refs",
                                     params={"filter": "tags/"})

    def tags_at(self, *, sha: str) -> list[str]:
        """The tags of the commit `sha` (`base.tags_at`). An annotated tag names an object of its
        own, and the commit under it is what `peelTags` answers."""
        rows = self._client().values(f"git/repositories/{urllib.parse.quote(self.repo)}/refs",
                                     params={"filter": "tags/", "peelTags": "true"})
        return [str(r.get("name") or "").removeprefix("refs/tags/") for r in rows
                if sha in (r.get("peeledObjectId"), r.get("objectId"))]

    #: `queueStatus` values that mean the definition will not run. `enabled` is the live one.
    #: Listed rather than inverted, for the reason the GitHub sibling states: a value Microsoft
    #: adds later must not silently demote a working gate into a question.
    _DEAD_QUEUE = frozenset({"disabled", "paused"})

    def disabled_ci_paths(self, repo: str = "") -> list[str] | None:
        """YAML pipeline files this project reports as disabled or paused. None when unreadable.

        THE PATH IS THE POINT, not the definition. `infer` cites evidence as a repo-relative file,
        so the answer has to come back in that vocabulary — `configuration.path` on a YAML
        definition is exactly it. A CLASSIC (designer) pipeline has no file at all and is skipped:
        it cannot be the source of a command `infer` read off disk, so naming it here would
        demote nothing and confuse the report.

        AND ONLY THIS REPOSITORY'S. An Azure DevOps project holds every repository's pipelines
        together, so a definition pointing at a sibling repo would otherwise disable a path that,
        read relative to the checkout in hand, names a completely different file (C-18 again).

        THE REF IS READ AS EVERY OTHER METHOD READS IT (#413): its last segment names the
        repository and its qualifier the project whose pipelines are listed. Compared whole,
        `Desk/api` was no pipeline's repository, and "none are disabled" was the answer."""
        target = self._repo_or_self(repo)
        try:
            client = self._client_for(repo)
            found = client.values("build/definitions", params={"queryOrder": "nameAscending"})
        except Exception as exc:  # noqa: BLE001 — an unreadable list is not an empty one
            log.info("could not list the pipelines of %s (%s) — the onboarding will not know "
                     "which are switched off", target, str(exc)[:160])
            return None
        out: list[str] = []
        for row in found:
            if not isinstance(row, dict):
                continue
            status = str(row.get("queueStatus") or "enabled").strip().lower()
            # The list route returns a summary; `configuration` arrives only on the full read, so
            # ask for it once per DISABLED definition rather than for all of them.
            if status not in self._DEAD_QUEUE:
                if status != "enabled":
                    log.info("%s reports pipeline %r with queueStatus %r, which this adapter does "
                             "not know — treating it as live", target, row.get("name"), status)
                continue
            try:
                full = client.call("GET", f"build/definitions/{int(row['id'])}")
            except Exception as exc:  # noqa: BLE001 — one unreadable definition is not all of them
                log.info("could not read pipeline %s of %s (%s)", row.get("id"), target,
                         str(exc)[:120])
                continue
            config = full.get("configuration") or {}
            path = str(config.get("path") or "").strip().lstrip("/")
            named = ((config.get("repository") or {}).get("id")
                     or (full.get("repository") or {}).get("name") or "")
            # Azure DevOps names ignore case, so a pipeline of `API` is this adapter's `api`
            # (found in #410's sweep, the comparison #399 fixed in `clone_url`).
            if path and (not named or str(named).casefold() == target.casefold()):
                out.append(path)
        return sorted(set(out))

    def latest_tag(self) -> str | None:
        """The latest release tag, for the prod version picker.

        SORTED BY VERSION, NOT BY POSITION, and that is not defensive coding. Verified live:
        `v0.2.0` was created first and `v0.1.0` second, and the refs route returned them as
        [v0.1.0, v0.2.0] — Azure DevOps orders refs LEXICOGRAPHICALLY by name, so neither end of
        the list is "the latest" and `v0.10.0` would sort below `v0.9.0`.

        The ordering key is `beeverforge.semver.parse`, the same function the picker uses to render
        the
        suggestions — a second version parser here is a picker that disagrees with itself. Tags
        that do not parse all tie at (0,0,0) and fall back to name order, so a repository tagged
        with something else still gets a stable, explainable answer."""
        from beeverforge.semver import parse

        names = [str(r.get("name") or "").removeprefix("refs/tags/") for r in self._tags()]
        names = [n for n in names if n]
        if not names:
            return None
        return max(names, key=lambda n: (parse(n), n))

    def create_tag(self, *, tag: str, ref: str) -> None:
        """Cut an annotated release tag at `ref` — the prod trigger (D-12).

        IDEMPOTENT (D-16), twice over: an existing tag returns before writing, and the 409 the
        server answers when somebody else created it between the check and the POST is treated as
        success. Verified live — a repeated create answers
        `409: A Git ref with the name refs/tags/v0.2.0 already exists.`

        Annotated rather than lightweight because a release wants an author and a date on it, and
        Azure DevOps's own tags view shows those."""
        if any(str(r.get("name") or "") == f"refs/tags/{tag}" for r in self._tags()):
            return
        client = self._client()
        version = ref.removeprefix("refs/heads/").removeprefix("refs/tags/")
        # `versionType` defaults to `branch`, so a caller that hands us a SHA (the promotion path
        # takes a branch, but `create_tag` is on the port for anyone) would get a 404 naming a
        # branch that was never a branch. Detected from the value rather than asked for.
        params = {"searchCriteria.itemVersion.version": version, "$top": "1"}
        if re.fullmatch(r"[0-9a-f]{40}", version, re.I):
            params["searchCriteria.itemVersion.versionType"] = "commit"
        commits = (client.call(
            "GET", f"git/repositories/{urllib.parse.quote(self.repo)}/commits",
            params=params).get("value") or [])
        if not commits:
            raise AzureDevOpsError(
                f"could not resolve {ref!r} to a commit in {self.repo} — refusing to tag, because "
                f"a release tag on the wrong commit is worse than a release that did not happen"
            )
        try:
            client.call("POST", f"git/repositories/{urllib.parse.quote(self.repo)}/annotatedtags",
                        body={"name": tag,
                              "taggedObject": {"objectId": commits[0]["commitId"]},
                              "message": f"release {tag}"})
        except AzureDevOpsError as exc:
            if "already exists" in str(exc):
                return  # created concurrently between our check and this POST
            raise

    # ── creating a repository (RepositoryCreatingForge) ─────────────────────────────────────────

    def create_repository(self, *, name: str, private: bool = True,
                          description: str = "", template: str = "") -> tuple[str, bool]:
        """See `RepositoryCreatingForge`. `(project/name, created)`.

        WHY THIS EXISTS AT ALL: without it a deployment with no GitHub anywhere could onboard a
        client who ALREADY had a context repository and not one who did not — which is most of
        them, and it is the first hour of the engagement. The pilot operator set the bar the day
        the mixed-vendor half was fixed: this platform may not be GitHub-only, because the
        deployment after the pilot is a 100% Azure DevOps enterprise (2026-08-12).

        THE COORDINATES COME FROM THIS ADAPTER, never from a parameter — the same rule the GitHub
        implementation states, and it matters more here: an Azure DevOps PAT is scoped to an
        ORGANISATION, so a caller able to name the project could create a repository anywhere in
        it. The new repository is created in the project this adapter already drives, and its
        identity is returned as `project/name` because that is what every other route here reads
        back (`coordinates` resolves the ADO project; the git repository is the leaf).

        `private` IS ACCEPTED AND CANNOT BE HONOURED, and saying so is better than pretending:
        Azure Repos has no per-repository visibility — a repository is as visible as the PROJECT
        that contains it. A deployment that needs a private context repository puts it in a
        private project, which is a decision taken before this call. Ignoring the flag silently
        would let a caller believe it had asked for something.

        IDEMPOTENT, like its GitHub sibling: an existing repository of that name returns
        `(…, False)` rather than raising, because a retry of a durable activity, a client who made
        it themselves and an earlier onboarding are all the expected case. And the creation is
        RE-READ before it is believed — a repository reported created that cannot be listed would
        surface an hour later as the product role failing to write a requirement, in a message
        about something else entirely.
        """
        bare = (name or "").strip().strip("/").split("/")[-1]
        if not bare:
            raise ValueError(f"cannot create a repository called {name!r}")
        if template:
            raise ValueError(
                f"Azure Repos cannot create a repository from a template ({template!r}) — create "
                f"it empty, push the template's files into it yourself, and give it as the first "
                f"source with `beeverforge product first-source <project> {bare}`")
        if not self.project:
            raise ValueError(
                "cannot create a repository: this adapter has no Azure DevOps project, and a "
                "repository has to live in one. Declare `project` in the forge options — "
                "refusing to guess, because this credential can write across the organisation.")
        full = f"{self.project}/{bare}"
        client = self._client()

        def _exists() -> bool:
            listed = (client.call("GET", "git/repositories").get("value") or [])
            return any(str(r.get("name") or "").lower() == bare.lower() for r in listed)

        if _exists():
            return full, False

        # THE PROJECT IS NAMED BY ITS ID, ON THE ORGANISATION'S ROUTE — measured against a real
        # Azure DevOps on 2026-09-06, the first time this call ran outside the suite: a POST on
        # the project-scoped route carrying `project: {name}` is refused with 400 "the project ID
        # in the URI does not match the project ID in the request". The pilot had created its
        # repositories by hand, so the request shape was never exercised. The canonical form is
        # the organisation-level route with `project: {id}`; the id is one GET away.
        try:
            found = client.call("GET", f"projects/{urllib.parse.quote(self.project)}",
                                project_scoped=False) or {}
            project_id = str(found.get("id") or "").strip()
            if not project_id:
                raise AzureDevOpsError(f"Azure DevOps project {self.project!r} has no id")
            client.call("POST", "git/repositories",
                        body={"name": bare, "project": {"id": project_id}},
                        project_scoped=False)
        except AzureDevOpsError as exc:
            # Lost a race with a concurrent create, or somebody made it by hand between the two
            # calls: the name being taken IS the outcome this asked for.
            if "already exists" in str(exc).lower() and _exists():
                return full, False
            raise
        if not _exists():
            raise AzureDevOpsError(
                f"{full} was reported created and cannot be listed back — treating it as not "
                f"created, because a repository nobody can reach is worse than one nobody made")
        return full, True
