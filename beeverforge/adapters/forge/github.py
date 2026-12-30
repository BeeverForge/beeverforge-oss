"""GitHubForge — branches, PRs, reviews, merges via the `gh` CLI (v1).

Runs as the bot when a token is provided (in the subprocess env, under the name `gh`
reads for the host: `github_host.gh_env`); falls back to ambient `gh` auth otherwise (dev only).
"""

from __future__ import annotations

import contextvars
import logging
import os
import re
import subprocess
import tempfile
import time
import urllib.parse
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from beeverforge.adapters import github_host, github_spend
from beeverforge.adapters.forge.base import (
    ADDED,
    CHANGED,
    CLAIM_REFS,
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
    Release,
    ReleasePage,
    Reran,
    ReviewComment,
    ReviewEvent,
    ThreadActFailed,
    card_of_key,
    claim_key,
    claim_ref,
    closed_work_item,
    error_anchored_excerpt,
    findings_for_the_head,
    settled,
    stage_path,
)
from beeverforge.adapters.forge.base import truncated as _truncated
from beeverforge.adapters.github_cli import (
    TITLE_LIMIT,
    LoginRefused,
    argv_too_long,
    body_too_long,
    credential_of,
    marked,
    nothing_named,
    refused,
)
from beeverforge.adapters.rate_limit import rate_limited, redact
from beeverforge.contracts import platform_mark
from beeverforge.observability.limits import ci_log_max
from beeverforge.util.bounded import BoundedDict

#: How many claim tags `claims_held` reads at once: the claims line's time stops growing one
#: claim after another, and many leftover claims cannot start an unbounded number of `gh`.
CLAIM_READS_AT_ONCE = 8

log = logging.getLogger("beeverforge.forge.github")


def discover_token() -> str | None:
    """The `gh` login's token on THIS machine, or None — never raises, never logs the value.

    THE GITHUB FORGE'S OWN CAPABILITY, reached through the credential registry's `github` row.
    It lived in `cli.py` as `_gh_token_if_logged_in`, which made the core spawn a vendor's CLI
    by name on a path that asks "what forge did you choose?" one line earlier. A convenience
    with a warning attached at the call site: it is a PERSON's credential, so the factory would
    commit as them. The generator says so in its remaining-steps list rather than here, because
    this function's job is only to answer whether one exists."""
    try:
        done = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=15,
                              env=github_host.gh_env(None))
    except (OSError, subprocess.SubprocessError):
        return None
    return (done.stdout or "").strip() or None if done.returncode == 0 else None

def _unsendable(title: str | None, body: str) -> str:
    """Why GitHub would not take this pull-request text, in one sentence with the remedy, or `""`.
    Neither is ever cut to fit: a refusal says so and the caller's own failure path answers it."""
    if title is not None and "\x00" in title:
        return ("the pull request's title holds a NUL character, which no command-line argument "
                "can carry; remove it from the title.")
    if title is not None and len(title) > TITLE_LIMIT:
        return (f"the pull request's title has {len(title):,} characters, over the "
                f"{TITLE_LIMIT:,} GitHub accepts; shorten the title, it is never cut.")
    return body_too_long(body, "the pull-request text")


_EVENT_FLAG = {
    "approve": "--approve",
    "comment": "--comment",
    "request-changes": "--request-changes",
}


def _ci_status_from_checks(checks: list[dict], *, required: bool = False) -> str:
    """Aggregate `gh pr checks --json bucket` rows into one CI state. Fail wins over pending
    wins over pass; an empty set is "none". `cancel` → failure: a cancelled required check must
    not read as green. `skipping` did not run, and what that means depends on the read:

    - over the REQUIRED checks (`required=True`) a skipped one is SATISFIED — the repository's own
      rules left it out of this diff (a path filter), and branch protection reads it so; a set
      that is all skipped is "success" (review of #320);
    - over every check, which is only asked when none is required, it is ignored, so a set that
      is all skipped is "none": nothing ran (#184)."""
    buckets = {(c.get("bucket") or "").lower() for c in checks}
    if not buckets:
        return "none"
    ran = buckets - {"skipping"}
    if "fail" in ran or "cancel" in ran:
        return "failure"
    if "pending" in ran:
        return "pending"
    if not ran:
        return "success" if required else "none"
    return "success"


#: A workflow run as GitHub links a check it ran: `https://<host>/<owner>/<repo>/actions/runs/
#: <run id>/job/<job id>` (recorded 2026-09-24), read after the host (`github_host.path_here`).
#: Another app's check run links to `/<repo>/runs/<id>`, and a commit status to wherever the app
#: that posted it chose.
_ACTIONS_RUN = re.compile(r"([^/]+/[^/]+)/actions/runs/(\d+)(?:/|$)")

#: GitHub not answering — a 5xx, as `gh api` says it (`HTTP 502: Bad Gateway`, `(HTTP 503)`). A
#: claim that met one is read back or asked again, never refused (#749).
_A_5XX = re.compile(r"\bHTTP 5\d\d\b")
#: THE CLAIM'S RELEASE (#750): delete the claim ref only while it points at `$before`, the object
#: it was read at — GitHub's one conditional delete of a ref (`RefUpdate.beforeOid`).
_RELEASE_A_CLAIM = (
    "mutation($repo: ID!, $name: GitRefname!, $before: GitObjectID!) { updateRefs(input: "
    "{repositoryId: $repo, refUpdates: [{name: $name, beforeOid: $before, "
    "afterOid: \"0000000000000000000000000000000000000000\"}]}) { clientMutationId } }")

#: How many failing runs the CI repair reads a log from, and so re-runs: the two `failed_ci_logs`
#: has read since #184. One bound for both, because a run re-run whose log the decision never
#: read is retried blind (measured 2026-10-20 with three red runs: logs of 1 and 2, re-run 1-3).
_RUNS_READ = 2

#: How a run that came to its end ended, for `runs_on`: one somebody cancelled, or that had nothing
#: to do, is neither green nor red. Any other word is a failure.
_HOW_IT_ENDED = {"success": "success", "neutral": "success", "cancelled": "cancelled",
                 "skipped": "cancelled"}

#: THE LARGEST ARTEFACT WHOSE NAMES ARE READ, in bytes: GitHub serves an artefact only as one zip,
#: so listing what is in it is downloading it, into memory. A larger one is "could not tell".
ARTEFACT_BYTES = 20 * 1024 * 1024


_redact = redact


# ---- merge gates: one wording for GitHub's two mechanisms (#184, #206) --------------------------
#
# A repository can set the same gate in a RULESET and in CLASSIC branch protection, and the two
# documents spell it differently (`require_code_owner_review` / `require_code_owner_reviews`,
# `required_review_thread_resolution` / `required_conversation_resolution.enabled`). Both are
# mapped through these, so a gate set twice is one row — named once, by one name.

def _not_a_gate(name: str, kind: str) -> dict:
    """How the base takes a merge, not whether this one may land: a base that wants the branch up
    to date or a queue is not asked to merge a named commit (`merge_policy`)."""
    return {"name": name, "blocking": False, "kind": kind, "remedy": ""}


def _process_gate(name: str, remedy: str) -> dict:
    return {"name": name, "blocking": True, "kind": "process", "remedy": remedy}


def _review_gates(*, approvals: object, code_owner: object, conversations: object) -> list[dict]:
    rows: list[dict] = []
    wanted = int(approvals or 0)
    if wanted > 0:
        rows.append(_process_gate(f"Required approving reviews ({wanted})",
                                  "A person with write access must approve the pull request."))
    if code_owner:
        rows.append(_process_gate("Code owner review",
                                  "A code owner of the changed files must approve the pull "
                                  "request."))
    if conversations:
        rows.append(_process_gate("Conversation resolution",
                                  "Resolve the open review conversations on the pull request."))
    return rows


def _signed_commits_gate() -> dict:
    return _process_gate("Signed commits",
                         "The factory's commits are not signed: exempt its identity from the "
                         "rule, or relax it for this branch.")


def _status_check_gates(required: object) -> list[dict]:
    """`required_status_checks` in either spelling: a ruleset's `[{context, integration_id}]`, or
    classic protection's `{checks: [{context, app_id}], contexts: [...]}` — the same object
    whether an administrator read the protection or anybody read the branch.

    `unknown`, NEVER `code`. What posts a status is not knowable before it has run once, and
    knowing the APP is not knowing the subject: on python/cpython@main (read 2026-09-19) GitHub
    Actions, app 15368, posts `lint` — and `DO-NOT-MERGE`, which no change to the code settles."""
    if isinstance(required, dict):
        # BOTH LISTS. A live answer says each check twice — `checks`, and the older `contexts`
        # GitHub is closing down — and its documented example says `contexts` alone. Naming each
        # once is `_named_once`'s work, downstream of every caller that reads this shape.
        required = [*(required.get("checks") or []), *(required.get("contexts") or [])]
    rows: list[dict] = []
    for check in required if isinstance(required, list) else []:
        context = str((check.get("context") if isinstance(check, dict) else check) or "").strip()
        if context:
            rows.append({"name": context, "blocking": True, "kind": "unknown"})
    return rows


def _ruleset_gates(rules: list) -> list[dict]:
    """ONLY RULES ABOUT THE PULL REQUEST ARE GATES. `deletion`, `non_fast_forward`,
    `required_linear_history` and the like constrain the branch or the merge method, not whether
    this pull request may land, and are left out."""
    rows: list[dict] = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        kind, params = rule.get("type"), rule.get("parameters") or {}
        if kind == "pull_request":
            rows += _review_gates(approvals=params.get("required_approving_review_count"),
                                  code_owner=params.get("require_code_owner_review"),
                                  conversations=params.get("required_review_thread_resolution"))
        elif kind == "required_signatures":
            rows.append(_signed_commits_gate())
        elif kind == "required_status_checks":
            rows += _status_check_gates(params.get("required_status_checks"))
            if params.get("strict_required_status_checks_policy"):
                rows.append(_not_a_gate("Branch up to date", "up-to-date"))
        elif kind == "merge_queue":
            # no gate: it says how a merge is made, and the merge of a named commit is not one
            rows.append(_not_a_gate("Merge queue", "queue"))
    return rows


def _classic_gates(protection: dict) -> list[dict]:
    """A readable `branches/<b>/protection`, typed as `_ruleset_gates` types the same gates.

    `required_linear_history`, `allow_force_pushes`, `allow_deletions` and `enforce_admins` are
    left out for the reason they are in a ruleset. A LOCKED BRANCH IS IN: it is read-only, so
    nothing merges until an administrator unlocks it, and no change to the code does that."""
    def enabled(key: str) -> bool:
        value = protection.get(key)
        return isinstance(value, dict) and value.get("enabled") is True

    reviews = protection.get("required_pull_request_reviews")
    reviews = reviews if isinstance(reviews, dict) else {}
    rows = _review_gates(approvals=reviews.get("required_approving_review_count"),
                         code_owner=reviews.get("require_code_owner_reviews"),
                         conversations=enabled("required_conversation_resolution"))
    if enabled("required_signatures"):
        rows.append(_signed_commits_gate())
    if enabled("lock_branch"):
        rows.append(_process_gate("Locked branch",
                                  "The branch is locked (read-only): a repository administrator "
                                  "must unlock it before anything can merge."))
    checks = protection.get("required_status_checks")
    if isinstance(checks, dict) and checks.get("strict"):
        rows.append(_not_a_gate("Branch up to date", "up-to-date"))
    return rows + _status_check_gates(checks)


def _named_once(rows: list[dict]) -> list[dict]:
    seen: set[str] = set()
    return [r for r in rows if not (r["name"] in seen or seen.add(r["name"]))]


#: One page of a repository's merged pull requests (#935): newest-updated first, with what a
#: `ChangeRequest` is built from. The body is read only to find the work item it closes.
_MERGED_QUERY = (
    "query($owner: String!, $name: String!, $first: Int!, $after: String) {"
    " repository(owner: $owner, name: $name) {"
    " pullRequests(states: MERGED, first: $first, after: $after,"
    " orderBy: {field: UPDATED_AT, direction: DESC}) {"
    " pageInfo { hasNextPage endCursor }"
    " nodes { number mergedAt updatedAt body } } } }")

#: One page of a repository's releases (#935), newest-created first — the only order GitHub
#: offers besides the name.
_RELEASES_QUERY = (
    "query($owner: String!, $name: String!, $first: Int!, $after: String) {"
    " repository(owner: $owner, name: $name) {"
    " releases(first: $first, after: $after, orderBy: {field: CREATED_AT, direction: DESC}) {"
    " pageInfo { hasNextPage endCursor }"
    " nodes { tagName isDraft publishedAt createdAt } } } }")


#: WHAT `gh pr checks` ASKS, WITHOUT THE WORKFLOW (#963). Its one query carries
#: `checkSuite{workflowRun{workflow{name}}}` whatever `--json` names (cli/cli v2.83.2,
#: `api/query_builder.go`), GitHub refuses that field to an App without Actions: Read, and `gh`
#: then drops the whole answer. So the rows are asked for here, and only then.
_CHECKS_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!, $after: String) {"
    " repository(owner: $owner, name: $name) { pullRequest(number: $number) {"
    " commits(last: 1) { nodes { commit { statusCheckRollup {"
    " contexts(first: 100, after: $after) { pageInfo { hasNextPage endCursor } nodes {"
    " __typename"
    " ... on CheckRun { name status conclusion startedAt detailsUrl checkSuite { id }"
    " isRequired(pullRequestNumber: $number) }"
    " ... on StatusContext { context state targetUrl description"
    " isRequired(pullRequestNumber: $number) }"
    " } } } } } } } } }")

#: WHY A PULL REQUEST'S CHECKS FAILED, which `gh pr checks` has no field for: one question for all
#: of them, 2 points of the 5,000 an hour, answered in 1.7 to 3.6 s (measured 2026-12-29). An
#: Actions job says it in its annotations and leaves `title` and `summary` empty; another app's
#: check says it in those two. `{steps}` is left out for an App without Actions: Read (#963).
_REASONS_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!) { rateLimit { cost }"
    " repository(owner: $owner, name: $name) { pullRequest(number: $number) {"
    " commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {"
    " __typename"
    " ... on CheckRun { name detailsUrl completedAt title summary{steps}"
    " annotations(first: 10) { nodes { annotationLevel message } } }"
    " ... on StatusContext { context targetUrl description }"
    " } } } } } } } } }")
#: How long that question may take. The checks are already read, and whoever waits for them waits
#: for this too: the watch's look at them has two minutes in all.
_REASONS_WITHIN = 20

#: An Actions job as its check links it. The address is of one attempt, so what GitHub says of it
#: once it failed stays true.
_ACTIONS_JOB = re.compile(r"[^/]+/[^/]+/actions/runs/\d+/job/\d+(?:[/?#]|$)")
#: The annotation every failed step leaves: said only when there is no other.
_ONLY_AN_EXIT = re.compile(r"Process completed with exit code \d+\.?$")
#: For how long a job with no steps is one that never started. GitHub forgets the steps of an old
#: job, and then answers 0 for one that ran: seen at 95 days and not at 85 (2026-12-29).
_STEPS_KEPT_DAYS = 80

#: Why each failed check failed, once GitHub said it, by pull request, name and link: a red check
#: is looked at every few minutes for days, and by every open page. When it was read, too: what is
#: not a reason of an Actions job is asked about again, because another app's check may fail again
#: at the same address, and a job's annotation may come after its end.
_REASONS: BoundedDict[tuple[str, str, str], tuple[float, tuple[str, bool]]] = BoundedDict(1000)
_REASONS_KEPT_SECONDS = 120

#: A check's state in `gh`'s five words (`pkg/cmd/pr/checks/aggregate.go`); any other is pending.
_BUCKETS = {"SUCCESS": "pass", "SKIPPED": "skipping", "NEUTRAL": "skipping", "ERROR": "fail",
            "FAILURE": "fail", "TIMED_OUT": "fail", "ACTION_REQUIRED": "fail",
            "CANCELLED": "cancel"}

#: What an App without the permission loses, for the worker's log and the doctor's line.
_NO_ACTIONS_READ = (
    "the GitHub App is not granted Actions: Read, so GitHub does not say which checks are this "
    "repository's own workflows. Checks are still read as green or red, but a red Actions check "
    "is not repaired from its log: a person is asked instead. Grant Actions in the App's "
    "Repository permissions and accept it on the installation (docs/setup/github.md)")

#: The pull requests this process already said it about: a poll every two minutes builds a new
#: adapter each time.
_SAID_NO_ACTIONS_READ: BoundedDict[str, bool] = BoundedDict(1000)


def _say_no_actions_read(pr: str) -> None:
    if pr in _SAID_NO_ACTIONS_READ:
        return
    _SAID_NO_ACTIONS_READ[pr] = True
    log.warning("BEEVERFORGE_GH_NO_ACTIONS_READ %s: %s", pr, _NO_ACTIONS_READ)


def _login_of(comment: dict) -> str:
    """The login `gh pr view --json comments` names a comment's author by, `""` when it names none
    (a deleted account is `ghost`, a login like any other)."""
    author = comment.get("author")
    return str(author.get("login") or "") if isinstance(author, dict) else ""


def _same_login(got: str, declared: str) -> bool:
    """Whether two logins are one account: case-blind, and `github-actions` is
    `github-actions[bot]` — `gh` drops the suffix the REST API and the web page show."""
    def bare(login: str) -> str:
        login = login.strip().lower()
        return login[:-len("[bot]")] if login.endswith("[bot]") else login
    return bool(got.strip()) and bare(got) == bare(declared)


def _the_platforms(said: dict, when: str) -> bool:
    """Whether the platform wrote a review comment or a review: this credential did, and it is an
    app's (no person signs in as one), signed, or older than the mark
    (`contracts/platform_mark.py`). A person's own token writes the person's words too (#1471)."""
    if not said.get("viewerDidAuthor"):
        return False
    return ((said.get("author") or {}).get("__typename") == "Bot"
            or platform_mark.carries(str(said.get("body") or ""))
            or platform_mark.older_than_the_mark(str(said.get(when) or "")))


class GitHubForge(ForgeAdapter):
    #: THE WORD THIS FORGE CLOSES ITS OWN ISSUE WITH, written only on a card it owns (#167, see
    #: `contracts/item_space.py`). It was declared because on GitHub it was the ONLY thing that
    #: closed a delivered issue: the tracker row's `set_state(DONE)` moved the board column or the
    #: `beeverforge:done` label and left the issue itself open. Since #180 the tracker row closes
    #: the issue at Done on every pairing, so this is no longer what delivery depends on. It stays
    #: for what it still gives: the pull request and its issue linked natively in the forge's own
    #: screens, and the issue closed at the merge rather than a step later. The tracker row reads
    #: the issue before it closes it, so on this pairing it finds the issue closed and writes
    #: nothing: one writer per close.
    closing_keyword = "Closes"

    #: `open_pr` TAKES THE CARD'S NUMBER (#515), for what the closing word above does not give the
    #: pull request: the milestone of its issue, which GitHub does not copy (#901).
    links_work_items = True

    #: `pr_checks`' ROWS SAY WHAT EACH CHECK IS (#184, `contracts/checks.py`): whether branch
    #: protection requires it, and whether it is one of this repository's own workflows (whose
    #: failing log `failed_ci_logs` can read) or a status some other app posted. The core reads
    #: the rows instead of the aggregate because of this declaration.
    checks_are_typed = True

    #: THE CHECKS THE PROJECT DECLARED A PLACE FOR THE FINDINGS OF, `{name: CheckDecl}` (manifest
    #: `checks:`, `contracts/checks.py::tell_declared_checks`). Empty otherwise, and then nothing
    #: in `pr_checks` or `failed_ci_logs` differs from what it was. Assigned, never mutated.
    declared_checks: dict = {}

    #: What this forge is called in a sentence a person or an agent reads (`base.display_name`).
    display_name = "GitHub"

    #: WHAT THIS FORGE CAN DO BEYOND THE PORT (`contracts/forge_capabilities.py`, #1299). The core
    #: asks for nothing that is not here, and a contract test holds each name.
    capabilities = frozenset({
        "merge_gates", "named_check", "check_findings", "check_reasons", "rerun_failed",
        "rerun_check",
        "review_comments", "answer_threads", "pr_ended_by", "claims", "release_claims",
        "changed_files", "file_link", "deploy_history", "run_contents", "test_run",
        "pinned_merge", "change_requests", "releases", "create_repository", "branch_protection",
        "credential_permissions", "published_releases",
    })

    #: GRAPHQL POINTS ONE DELIVERY PAGE COSTS (#935). GitHub charges a query by the nodes it may
    #: return — each connection's `first` over 100, rounded up, summed — and `_MERGED_QUERY` and
    #: `_RELEASES_QUERY` each ask ONE connection of at most 100 nodes with nothing nested in it:
    #: one point. A query that nests a connection must raise this, or the read overspends.
    delivery_page_cost = 1

    def __init__(self, repo: str, *, token: str | None = None, token_provider=None,
                 refused: str = "") -> None:
        self.repo = repo  # "owner/name"
        self._static_token = token
        self._token_provider = token_provider  # re-mints a fresh token at use (long jobs)
        #: why the credential store refused the credential this forge was meant to use (#742) —
        #: then it runs nothing on the machine's own login (`github_cli.credential_of`)
        self.refused = refused
        #: GitHub refused this adapter the workflow of a check (#963): `gh pr checks` is not asked
        #: again, `_checks_without_the_workflow` is
        self._no_actions_read = False
        #: what `pr_checks` read of the statuses that carry their own words (`check_reasons`)
        self._described: dict[tuple[str, str], str] = {}

    @property
    def token(self) -> str | None:
        # resolved at each use so a job that outlives the ~1h App token still pushes (H3): the
        # provider is the App minter, or for a token a rotating store holds the store read again
        # (`credentials.stored_token_provider`, #236); a static token is the one composed with
        return credential_of(self)

    def _env(self) -> dict[str, str]:
        return github_host.gh_env(self.token)

    def _env_or_refusal(
            self, args: list[str]) -> dict[str, str] | subprocess.CompletedProcess[str]:
        """The environment `gh` runs `args` in, or the failed call that answers them unrun."""
        # NEVER A GUESSED REPOSITORY, OWNER OR BRANCH (`adapters/github_cli.py`), as the
        # tracker's row
        why = nothing_named(args)
        if why:
            log.warning("BEEVERFORGE_GH_NOTHING_NAMED %s", why)
            return refused(args, why)
        try:
            return self._env()
        except LoginRefused as exc:
            # A FAILED CALL, SAID, as every other refusal of this method is — `gh` never runs
            log.warning("BEEVERFORGE_GH_LOGIN_REFUSED %s", exc)
            return refused(args, str(exc))

    def _gh(self, args: list[str], timeout: int = 120, *,
            stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        # A PULL-REQUEST TEXT GOES ON STDIN (`stdin=`, with `--body-file -`), never as one argv
        # element, as the tracker's row: Linux refuses an element of MAX_ARG_STRLEN bytes or more
        # with E2BIG before `gh` starts, and GitHub's limit is in characters, so a 3-byte script
        # crossed the byte ceiling at about 43,690 characters. One that still reaches the kernel is
        # answered by name (`github_cli.argv_too_long`); any other OSError is raised unchanged.
        env = self._env_or_refusal(args)
        if isinstance(env, subprocess.CompletedProcess):
            return env
        p = None
        try:
            p = subprocess.run(
                ["gh", *args], input=stdin, capture_output=True, text=True, timeout=timeout,
                env=env,
            )
            return p
        except OSError as exc:
            return argv_too_long(args, exc, log)
        finally:
            # a merge or a close moves cards by the project's own automation
            from beeverforge.adapters.tracker.github_project import drop_shared_board_after

            drop_shared_board_after(args)
            github_spend.SPEND.note(env.get(github_host.token_variable()), args, p)

    #: The clock a rate limit's reset is read against (#698); a test injects its own.
    clock: Callable[[], float] = time.time

    def _failure(self, p: subprocess.CompletedProcess[str], message: str) -> RuntimeError:
        """The error a failed `gh` call raises: `RateLimited`, with its reset, when the limit
        is what refused it (#698); otherwise the generic `message`, as before."""
        return rate_limited(p, message, clock=self.clock) or RuntimeError(message)

    def _write(self, args: list[str], *, body: str,
               title: str | None = None) -> subprocess.CompletedProcess[str]:
        """The one way a pull-request text reaches `gh`: `args`, then `--title` when there is one,
        then `--body-file -` with the text on stdin. Each text has its lone surrogates marked
        (`github_cli.marked`); one GitHub would not take (`_unsendable`) is a failed call before
        `gh` runs, which each caller answers on its own failure path."""
        body = marked(body)
        if title is not None:
            title = marked(title)
            args = [*args, "--title", title]
        args = [*args, "--body-file", "-"]
        why = _unsendable(title, body)
        if why:
            log.warning("BEEVERFORGE_PR_TEXT_REFUSED `gh %s`: %s", " ".join(args[:2]), why)
            return refused(args, why)
        return self._gh(args, stdin=body)

    def push_remote(self) -> str | None:
        # GitHub scheme: the token is the password for the x-access-token user.
        if not self.token:
            return None
        return f"https://x-access-token:{self.token}@{self._host()}/{self.repo}.git"

    def authenticated_url(self, url: str) -> str:
        """`url` with this adapter's token as the x-access-token password — if it is on THIS
        GitHub, which for an Enterprise deployment is not github.com."""
        from beeverforge.adapters.forge.base import carries_credentials, host_of

        token = self.token
        if not token or carries_credentials(url) or host_of(url) != self._host():
            return url
        return url.replace("https://", f"https://x-access-token:{token}@", 1)

    def item_space(self) -> tuple[str, str] | None:
        """Where the `#N` a pull request, a commit or a closing keyword here names an item: this
        repository, on this host (#167). The tracker row answers the same tuple for a card that
        lives in this repository — and only then does the job write the card's `#N` into what this
        forge reads. See `contracts/item_space.py`."""
        repo = (self.repo or "").strip().strip("/")
        return ("github", f"{self._host()}/{repo}".lower()) if repo else None

    def _host(self) -> str:
        """Which GitHub this adapter is talking to — github.com, or an Enterprise deployment."""
        return github_host.host()

    def clone_url(self, repo: str, *, token: str | None) -> str:
        """`https://x-access-token:<token>@<host>/<owner>/<name>.git`, or the plain URL.

        `GH_HOST` is honoured for the same reason `ticket_url` honours it: a GitHub Enterprise
        deployment is not on github.com, and a clone aimed there fails with a 404 that reads like a
        missing repository rather than like a wrong host. The bare `github.com` literal this
        replaced did not even have that."""
        host = self._host()
        name = (repo or self.repo or "").strip().strip("/")
        if token:
            return f"https://x-access-token:{token}@{host}/{name}.git"
        return f"https://{host}/{name}.git"

    # ---- reading an ARBITRARY repository -------------------------------------------------------

    def _repo_or_self(self, repo: str) -> str:
        """`owner/name` for whichever repository the caller meant. "" means this adapter's own."""
        return (repo or "").strip().strip("/") or self.repo

    def _gh_read(self, args: list[str], what: str) -> subprocess.CompletedProcess[str] | None:
        """`_gh` for the three reads below, with a FAILURE OF THE PROCESS folded into "could not
        read" instead of thrown. None = the command never produced an answer at all.

        `subprocess.run` does not answer for every failure — it RAISES for two of them: a `gh` that
        hangs past the 120s timeout (`TimeoutExpired`) and a `gh` that is not on PATH in the first
        place (`FileNotFoundError`, the shape a worker image without the CLI takes). Every other
        method in this class lets those escape, and for a write that is right: a PR that could not
        be opened must stop the job. These three are different, and the port says so in two places
        — `delete_branch` promises NEVER RAISES because its caller is an hourly convergence sweep
        that must survive one bad hour, and both reads promise None as the word for a failed read.
        An escaping exception is a third answer no caller is written for, and the Azure sibling
        does not produce it: its transport errors already arrive as `AzureDevOpsError` and come
        back as None/False. Two providers behind one port must fail in the same vocabulary, or the
        product's claim that a provider is configuration stops being true at the first timeout.
        """
        try:
            answered = self._gh(args)
        except (subprocess.SubprocessError, OSError) as exc:
            # `gh` never answered, so there is nothing to parse and nothing to conclude.
            log.warning("gh could not be run to %s: %s", what, _redact(str(exc))[:200])
            return None
        # A SPENT RATE LIMIT IS NEITHER "UNREADABLE" NOR "NOT THERE" (#698): it is raised as
        # itself, with its reset, so a caller that can wait does, and one that cannot is not
        # told a branch is absent or a pull request was never opened.
        self._raise_if_limited(answered)
        return answered

    def _raise_if_limited(self, p: subprocess.CompletedProcess[str]) -> None:
        """Raise `RateLimited` when `p` is the forge refusing for its rate limit; else nothing."""
        limited = rate_limited(p, clock=self.clock)
        if limited is not None:
            raise limited

    def list_branches(self, repo: str = "", *, prefix: str = "") -> list[str] | None:
        """Bare branch names, filtered server-side by `prefix`. `[]` = none; `None` = unreadable.

        `git/matching-refs/heads/<prefix>` RATHER THAN `/branches`, which is what the product
        module shells out to today. The branches route cannot filter, so a documentation
        repository with a thousand branches is paged through in full to find nine `req/*` ones.
        Verified live on this platform's own GitHub repository: matching-refs answers `[]` for a
        prefix nothing matches and 404s for a repository that is not there — exactly the two-answer
        split this method has to make — and it answers an ARRAY even when one ref matches, unlike
        the older `git/refs/{ref}` route, which answers a bare object and would break a parser on
        the single-branch repository.

        `--paginate` IS LOAD-BEARING AND ONE `json.loads` IS ENOUGH, which is two facts that argue
        with each other until you measure them. Without the flag GitHub hands back the first page
        and nothing that says there was a second, so a repository over `per_page` silently loses
        branches. With it, `gh` (2.83.2) MERGES the pages into a single JSON array rather than
        concatenating one document per page — checked by forcing `per_page=1` against a
        two-branch repository and finding no `][` anywhere in the output. A parser written for the
        concatenated shape would be defending against something this tool does not do.
        """
        import json as _json

        path = f"repos/{self._repo_or_self(repo)}/git/matching-refs/heads/"
        # `safe="/"` because a branch prefix is a path here: `req/` must stay two segments.
        path += urllib.parse.quote((prefix or "").lstrip("/"), safe="/")
        p = self._gh_read(["api", "--paginate", f"{path}?per_page=100"],
                          f"list the branches of {self._repo_or_self(repo)}")
        if p is None:
            return None  # `_gh_read` already logged why the command produced nothing
        if p.returncode != 0:
            log.warning("could not list the branches of %s: %s",
                        self._repo_or_self(repo), _redact(p.stderr)[-200:])
            return None
        try:
            rows = _json.loads(p.stdout or "[]")
        except ValueError:
            log.warning("gh api matching-refs returned output that is not JSON for %s",
                        self._repo_or_self(repo))
            return None
        if not isinstance(rows, list):
            # An answer we do not understand is not an empty repository. `[]` here would tell the
            # product module there are no proposals in flight and let it mint a number already
            # taken by one.
            log.warning("gh api matching-refs answered a %s rather than a list for %s",
                        type(rows).__name__, self._repo_or_self(repo))
            return None
        names = [str((r or {}).get("ref") or "") for r in rows if isinstance(r, dict)]
        return [n.removeprefix("refs/heads/") for n in names if n.startswith("refs/heads/")]

    def delete_branch(self, name: str, *, repo: str = "") -> bool:
        """True when the branch is gone, False when it may still be there. See the port.

        THE EXIT STATUS IS NOT THE ANSWER, and that is the whole method. `gh api -X DELETE
        repos/…/git/refs/heads/<b>` answers `422 Reference does not exist` for a branch that was
        already deleted and `403` for one the credential may not touch, and both exit 1 — so a
        provider that returns `p.returncode == 0` reports a refusal as a successful cleanup and a
        sweep re-tries it hourly for ever with nothing in the log. Both statuses were observed
        live against this repository (the 422 by deleting a branch that does not exist, which is
        a request that changes nothing).

        So a failure is resolved by RE-READING the refs, which is the only evidence that settles
        it. A re-read that itself fails is False: not knowing is not the same as gone, and this
        method's False costs one wasted sweep while a wrong True loses the branch from the sweep's
        attention permanently.
        """
        branch = (name or "").strip().strip("/")
        if not branch:
            log.warning("refusing to delete an unnamed branch in %s", self._repo_or_self(repo))
            return False
        target = self._repo_or_self(repo)
        p = self._gh_read(["api", "-X", "DELETE", f"repos/{target}/git/refs/heads/{branch}"],
                          f"delete {branch} in {target}")
        if p is None:
            # `gh` never ran, so the branch is certainly still there. False is the answer that
            # keeps it in the sweep's attention, which is what NEVER RAISES buys.
            return False
        if p.returncode == 0:
            return True
        present = self.list_branches(target, prefix=branch)
        if present is None:
            log.warning("could not delete %s in %s (%s) and could not re-read the branch list "
                        "either — reporting it as still there", branch, target,
                        _redact(p.stderr)[-160:])
            return False
        if branch in present:
            log.warning("%s in %s was NOT deleted (%s) — it is still on the remote",
                        branch, target, _redact(p.stderr)[-200:])
            return False
        log.info("%s was already gone from %s — nothing to delete", branch, target)
        return True

    def pr_for_head(self, head: str, *, repo: str = "") -> str | None:
        """The newest pull request opened from `head`, any state. "" = none; None = unreadable.

        SORTED HERE RATHER THAN TRUSTED FROM `gh`. A `req/*` branch really can carry several pull
        requests — proven on the Azure side, where one probe branch answered three — and "the
        newest" is only meaningful if something guarantees the order. `gh pr list` happens to sort
        newest-first today; asking for `createdAt` and taking the maximum makes that a property of
        this method instead of a property of a CLI's default, and costs one JSON field.

        A NON-LIST ANSWER IS UNREADABLE, NOT AN ABSENCE — the same check `list_branches` makes two
        methods up, which is where it was learned. Iterating a JSON OBJECT yields its keys, so
        `{"message": "Moved Permanently"}` survives `json.loads`, filters down to no rows and reads
        as `""`: this branch was never proposed. That is the single answer that makes the caller
        open a duplicate pull request, and it is the collapse the whole port exists to prevent.
        """
        import json as _json

        p = self._gh_read(["pr", "list", "--repo", self._repo_or_self(repo), "--head", head,
                           "--state", "all", "--json", "url,createdAt"],
                          f"look up the pull requests for {head}")
        if p is None:
            return None
        if p.returncode != 0:
            log.warning("could not look up the pull requests for %s: %s",
                        head, _redact(p.stderr)[-200:])
            return None
        try:
            answer = _json.loads(p.stdout or "[]")
        except ValueError:
            log.warning("gh pr list returned malformed JSON for head %s", head)
            return None
        if not isinstance(answer, list):
            log.warning("gh pr list answered a %s rather than a list for head %s — unreadable, "
                        "not absent", type(answer).__name__, head)
            return None
        if not answer:
            return ""
        rows = [r for r in answer if isinstance(r, dict)]
        if not rows:
            log.warning("gh pr list answered %d rows this adapter cannot read for head %s",
                        len(answer), head)
            return None
        newest = max(rows, key=lambda r: str(r.get("createdAt") or ""))
        # A row with no URL is an answer we cannot use, not an absent pull request.
        return (str(newest.get("url") or "").strip() or None)

    # ---- pull requests -------------------------------------------------------------------------

    def open_pr(self, *, head: str, base: str, title: str, body: str, repo: str = "",
                work_items: Sequence[str] = ()) -> str:
        pr = self._opened(head=head, base=base, title=title, body=body, repo=repo)
        for item in work_items:
            self._carry_the_milestone(pr, item, repo=self._repo_or_self(repo))
        return pr

    def _carry_the_milestone(self, pr: str, item: str, *, repo: str) -> None:
        """The milestone of issue `item`, put on the pull request opened for it (#901).

        THE PERSON'S CHOICE STANDS: a pull request that already has one keeps it, so a retry, or a
        later attempt on the same branch, never moves it back. A card with none writes nothing.

        NEVER RAISES, for `_bring_up_to_date`'s reason: the pull request is open. The REST route,
        by number, because `gh pr edit --milestone` goes by title. Its answer is read back: GitHub
        DROPS a milestone from a token without push access, and still answers 200."""
        number = pr.rstrip("/").rsplit("/", 1)[-1]
        said = ".milestone.number // empty"

        def ask(*args: str) -> str:
            p = self._gh(["api", *args, "--jq", said])
            if p.returncode != 0:
                raise RuntimeError(_redact(p.stderr or "").strip()[-200:] or "gh api failed")
            return p.stdout.strip()

        try:
            wanted = ask(f"repos/{repo}/issues/{item}")
            if not wanted or ask(f"repos/{repo}/issues/{number}"):
                return
            got = ask("--method", "PATCH", f"repos/{repo}/issues/{number}",
                      "-F", f"milestone={wanted}")
            if got != wanted:
                raise RuntimeError("GitHub took the request and left the milestone out, as it "
                                   "does for a token without push access")
        except (RuntimeError, subprocess.SubprocessError, OSError) as exc:
            log.warning("BEEVERFORGE_PR_MILESTONE_NOT_SET pr=%s — it does not carry the milestone "
                        "of its issue %s (%s)", pr, item, str(exc)[:300])

    def _opened(self, *, head: str, base: str, title: str, body: str, repo: str) -> str:
        target = self._repo_or_self(repo)
        # Idempotent (D-16): if an open PR already exists for this branch — a retry,
        # or a re-triggered job — return it instead of opening a second one. Scoped to `target`
        # and not to `self.repo`: on the product path this is the DOCS repository, and a lookup
        # aimed at the code would answer "no PR" about every proposal ever made.
        existing = self._open_pr_for_head(head, repo=target)
        if existing:
            # …AND BROUGHT UP TO DATE with what this call was handed (#304, see the port): a retry
            # hands the same text, a later attempt on this head describes the commit now on it.
            self._bring_up_to_date(existing, repo=target, title=title, body=body)
            return existing
        p = self._write(
            ["pr", "create", "--repo", target, "--head", head, "--base", base],
            title=title, body=body,
        )
        if p.returncode != 0:
            try:  # lost a race with a concurrent create?
                recovered = self._open_pr_for_head(head, repo=target)
            except RuntimeError as exc:
                # We lost a race and then could not find the winner either — the caller will treat
                # this as "no PR", which is the one case where a duplicate can be opened.
                log.warning("could not recover the PR for %s after a race (%s)",
                            head, str(exc)[:120])
                recovered = None
            if recovered:
                return recovered
            raise self._failure(p, f"gh pr create failed: {_redact(p.stderr)}")
        return p.stdout.strip()

    def _bring_up_to_date(self, pr: str, *, repo: str, title: str, body: str) -> bool:
        """`gh pr edit --title --body-file -`, the text on stdin, on the open pull request
        `open_pr` is answering with (#304). True when the forge took it.

        IN THE REPOSITORY THE LOOKUP FOUND IT IN, so the write goes where the read went — on the
        product path that is the documentation repository, not this adapter's own.

        A REFUSAL IS NOT RAISED AND NOT SILENT, for `set_pr_body`'s reason: the pull request exists
        and the work under it is pushed, so failing the attempt over a description would lose the
        half that worked — but the pull request now describes an earlier attempt, and the log says
        so by name."""
        try:
            done = self._write(["pr", "edit", pr, "--repo", repo], title=title, body=body)
        except (subprocess.SubprocessError, OSError) as exc:
            done = subprocess.CompletedProcess(args=["gh"], returncode=1, stderr=str(exc))
        if done.returncode != 0:
            log.warning("BEEVERFORGE_PR_BODY_REFUSED pr=%s — the pull request still describes an "
                        "earlier attempt, not the commit that is its head (%s)", pr,
                        _redact(done.stderr or "").strip()[-200:])
            return False
        return True

    def _open_pr_for_head(self, head: str, *, repo: str = "") -> str | None:
        """The OPEN pull request on `repo` ("" = this adapter's own), or None — `open_pr`'s
        idempotency check and nothing else.

        RENAMED AWAY FROM `_pr_for_head` when the public `pr_for_head` arrived, because the two
        differ by one underscore and disagree about what None means: here None is "there is no
        open PR" and a failed lookup RAISES; there None is "I could not read" and a clean empty
        answer is "". Two neighbouring methods with inverted sentinels is the kind of collision
        that gets found by a duplicate pull request in production."""
        p = self._gh(
            ["pr", "list", "--repo", self._repo_or_self(repo), "--head", head, "--state", "open",
             "--json", "url", "--jq", ".[0].url"]
        )
        # a FAILED lookup is "unknown", not "no PR" — raise so callers don't blindly
        # create a duplicate on a transient error (idempotency, engineering.md #3).
        if p.returncode != 0:
            raise self._failure(p, f"gh pr list failed: {_redact(p.stderr)}")
        return p.stdout.strip() or None

    def user_account(self) -> str:
        """The login of the user account this credential is — `""` for an app's installation,
        which the route refuses, and when GitHub did not say (`doctor`, #1471)."""
        got = self._gh_read(["api", "user", "--jq", 'select(.type == "User") | .login'],
                            "read whose credential this is")
        return (got.stdout or "").strip() if got is not None and got.returncode == 0 else ""

    def review_pr(self, *, pr: str, event: ReviewEvent, body: str) -> None:
        self._write(["pr", "review", pr, "--repo", self.repo, _EVENT_FLAG[event]],
                    body=platform_mark.signed(body))

    def request_reviewers(self, *, pr: str, reviewers: list[str]) -> None:
        if not reviewers:
            return
        self._gh(["pr", "edit", pr, "--repo", self.repo, "--add-reviewer", ",".join(reviewers)])

    #: A NAMED HEAD IS NEVER ARMED: `gh pr merge --auto --match-head-commit` forwards
    #: `expectedHeadOid` to `enablePullRequestAutoMerge`, which GitHub checks when the auto-merge is
    #: enabled and not when it later fires — a push by somebody with write access leaves it on.
    #: So GitHub does not claim to arm a named commit; the watch merges the checked head itself.
    arms_a_named_head = False
    #: A NAMED COMMIT CAN BE COMPLETED AT ONCE, though (`merge_pr` with `head`), and the watch
    #: uses that after a clean read to land the exact commit it checked (`_auto_merge`).
    pins_its_merge_at_once = True
    #: Seconds waited, ask by ask, for a commit just pushed to show on its pull request.
    push_shows_seconds = (2, 4)

    def merge_pr(self, *, pr: str, repo: str = "", head: str = "") -> None:
        # --auto arms auto-merge (merges once required checks pass) — but it needs the
        # repo to have auto-merge + branch protection enabled. Where it doesn't, fall
        # back to an immediate squash merge so the autonomy chain isn't broken (A3).
        # A HEAD THE CALLER CHECKED IS MERGED AT ONCE AND NEVER ARMED: GitHub checks
        # `--match-head-commit` when a merge is asked, but an auto-merge armed for it stays
        # armed after a push by somebody with write access and merges that commit instead. A
        # push takes a moment to show on its pull request, so a refusal while it shows another
        # commit is asked again, twice.
        target = self._repo_or_self(repo)
        if not head:
            p = self._gh(["pr", "merge", pr, "--repo", target, "--squash", "--auto"])
            if p.returncode != 0:
                p = self._gh(["pr", "merge", pr, "--repo", target, "--squash"])
            if p.returncode != 0:
                raise self._failure(p, f"gh pr merge failed: {_redact(p.stderr)}")
            return
        pinned = ["--match-head-commit", head]
        for wait in (*self.push_shows_seconds, None):
            p = self._gh(["pr", "merge", pr, "--repo", target, "--squash", *pinned])
            if p.returncode == 0:
                return
            if wait is None or self.pr_head_sha(pr=pr) == head:
                break
            time.sleep(wait)
        raise self._failure(p, f"gh pr merge failed: {_redact(p.stderr)}")

    def force_merge(self, *, pr: str) -> None:
        """Merge NOW, bypassing the up-to-date / required-check gate — the executable option a
        human picks when a PR keeps starving behind a busy base (owner: the factory acts on the
        decision). Uses admin override; raises if even that is refused (then it stays parked)."""
        p = self._gh(["pr", "merge", pr, "--repo", self.repo, "--squash", "--admin"])
        if p.returncode != 0:
            raise self._failure(p, f"gh pr merge --admin failed: {_redact(p.stderr)}")

    def force_merge_pinned(self, *, pr: str, head: str) -> None:
        """`force_merge`, refused by GitHub unless the pull request's head is still `head` (#1200,
        `forge/base.py::force_merge_at`): `--match-head-commit`, so a push that lands after the
        named check was read on `head` is not merged on that read. Raises when refused."""
        p = self._gh(["pr", "merge", pr, "--repo", self.repo, "--squash", "--admin",
                      "--match-head-commit", head])
        if p.returncode != 0:
            raise self._failure(p, f"gh pr merge --admin --match-head-commit failed: "
                                   f"{_redact(p.stderr)}")

    def complete_named(self, *, pr: str, head: str) -> None:
        """Merge `pr` at the commit `head` and at no other (`base.complete_at`): `gh pr merge` with
        `--match-head-commit`, NO `--auto` (nothing waits armed for a later push) and NO `--admin`.
        NOT REHEARSED on a live repository. On a branch with a merge queue the same command puts
        the pull request in the queue, so a base with one is left out (`merge_policy`)."""
        from beeverforge.adapters.forge.base import TheHeadMoved

        p = self._gh(["pr", "merge", pr, "--repo", self.repo, "--squash",
                      "--match-head-commit", head])
        if p.returncode != 0:
            if "head branch was modified" in (p.stderr or "").lower():
                raise TheHeadMoved(_redact(p.stderr))
            raise self._failure(p, f"gh pr merge --match-head-commit failed: {_redact(p.stderr)}")

    def close_pr(self, *, pr: str, reason: str = "") -> None:
        """`gh pr close` — closes without merging and LEAVES THE BRANCH. Deliberately no
        `--delete-branch`: the work must survive a discard, so the answer is reversible."""
        argv = ["pr", "close", pr, "--repo", self.repo]
        if reason.strip():
            argv += ["--comment", platform_mark.signed(reason.strip()[:500])]
        p = self._gh(argv)
        if p.returncode != 0:
            raise self._failure(p, f"gh pr close failed: {_redact(p.stderr)}")

    def repository_of_pr(self, pr: str) -> str:
        """`owner/name` out of a pull request's address (`base.repository_of_change`)."""
        import re

        found = re.search(r"://[^/]+/([^/]+/[^/]+)/pull/\d+", str(pr or ""))
        return found.group(1) if found else ""

    def pr_merged(self, *, pr: str) -> bool:
        """Whether the PR (URL or number) has actually been merged — the workflow's
        durable wait-for-merge gate before promotion (A2)."""
        import json as _json

        p = self._gh(["pr", "view", pr, "--repo", self.repo, "--json", "mergedAt"])
        if p.returncode != 0:
            raise self._failure(p, f"gh pr view failed: {_redact(p.stderr)}")
        try:
            return bool(_json.loads(p.stdout or "{}").get("mergedAt"))
        except ValueError as exc:
            raise RuntimeError("gh pr view returned malformed JSON") from exc

    def change_refs(self, *, pr: str):
        """The branch the pull request is on, the one it goes into, and its head commit, read in
        one answer (`base.change_refs_of`)."""
        import json as _json

        from beeverforge.adapters.forge.base import ChangeRefs

        p = self._gh(["pr", "view", pr, "--repo", self._repo_or_self(""),
                      "--json", "headRefName,baseRefName,headRefOid"])
        if p.returncode != 0:
            raise self._failure(p, f"gh pr view failed: {_redact(p.stderr)}")
        try:
            data = _json.loads(p.stdout or "{}")
        except ValueError as exc:
            raise RuntimeError("gh pr view returned malformed JSON") from exc
        return ChangeRefs(branch=str(data.get("headRefName") or ""),
                          base=str(data.get("baseRefName") or ""),
                          head=str(data.get("headRefOid") or ""))

    def pr_status(self, *, pr: str, repo: str = "") -> str:
        """The PR's lifecycle state for the durable merge-watch: "merged" | "closed" | "open".
        A `mergedAt` timestamp wins (state may lag). "closed" means a human closed the PR
        WITHOUT merging — the watch must stop immediately instead of polling until the merge
        deadline (which would freeze the floor for days on a floor of one). "open" keeps the
        watch going. Reads state+mergedAt in ONE call so the poll adds no extra history.

        `repo` is the port's rule: "" is this adapter's own, and a `pr` that is a full URL wins
        over it — measured, `gh pr view <url of A#6> --repo <B>` answers A#6 and says nothing
        about the argument it ignored. It matters for a BARE number, where `--repo` is the only
        thing that decides which repository's #2 the answer is about."""
        import json as _json

        p = self._gh(["pr", "view", pr, "--repo", self._repo_or_self(repo),
                      "--json", "state,mergedAt"])
        if p.returncode != 0:
            raise self._failure(p, f"gh pr view failed: {_redact(p.stderr)}")
        try:
            data = _json.loads(p.stdout or "{}")
        except ValueError as exc:
            raise RuntimeError("gh pr view returned malformed JSON") from exc
        if data.get("mergedAt"):
            return "merged"
        if (data.get("state") or "").upper() == "CLOSED":
            return "closed"
        return "open"

    def pr_ended_by(self, *, pr: str) -> str:
        """The login of whoever merged `pr` — or, closed without merging, whoever closed it — or
        `""`: still open, or not readable (#766).

        NOT ON THE PORT, BUT DECLARED, AS `pr_ended_by` (`contracts/forge_capabilities.py`), and
        asked through `asked`: it only NAMES the person in the note a job leaves when its pull
        request was merged or closed outside it, and a forge that cannot say leaves the note
        without a name rather than failing the ending. A pull request has no field for who closed
        it without merging (`mergedBy` is the merge's): the actor of its last `closed` event is
        that person, read from the issue's events
        (`repos/<repo>/issues/<n>/events`), the same record the forge's own page shows."""
        import json as _json

        p = self._gh(["pr", "view", pr, "--repo", self.repo, "--json", "mergedBy"])
        if p.returncode != 0:
            return ""
        try:
            data = _json.loads(p.stdout or "{}")
        except ValueError:
            return ""
        merged = str(((data or {}).get("mergedBy") or {}).get("login") or "")
        return merged or self._closed_by(pr)

    def _closed_by(self, pr: str) -> str:
        """The actor of `pr`'s last `closed` event, or "" — none, or not readable (said in the log
        by `_api_read`)."""
        number = pr.rstrip("/").rsplit("/", 1)[-1].lstrip("#")
        if not number.isdigit():
            return ""
        events, _why = self._api_read(f"repos/{self._repo_of_pr(pr)}/issues/{number}/events"
                                      "?per_page=100", f"read who closed {pr}", list)
        closed = [e for e in events or [] if isinstance(e, dict) and e.get("event") == "closed"]
        return str(((closed[-1].get("actor") or {}) if closed else {}).get("login") or "")

    def mergeable_state(self, *, pr: str) -> str:
        """The PR's mergeability, so the merge-watch can KEEP IT FRESH instead of waiting on a
        merge that will never fire. GitHub's mergeStateStatus, lowercased: 'clean' (ready to
        merge), 'behind' (base advanced — needs an update or auto-merge stalls), 'blocked'
        (required checks pending/failing or a review required), 'dirty' (conflicts — a human
        must resolve), 'unstable'/'has_hooks', or 'unknown'. Best-effort — 'unknown' on error so
        the loop degrades to plain polling rather than crashing."""
        return self.mergeable_state_at(pr=pr).partition("@")[0]

    def mergeable_state_at(self, *, pr: str) -> str:
        """`mergeable_state` with the head commit it was read on: `clean@<sha>` or
        `unstable@<sha>`, asked of GitHub in the same `gh pr view` so the state and the commit
        the merge is pinned to cannot disagree about a pull request that just moved."""
        import json as _json

        p = self._gh(["pr", "view", pr, "--repo", self.repo,
                      "--json", "mergeStateStatus,headRefOid"])
        if p.returncode != 0:
            return "unknown"
        try:
            data = _json.loads(p.stdout or "{}") or {}
            state = (data.get("mergeStateStatus") or "unknown").lower()
            head = str(data.get("headRefOid") or "")
        except ValueError:
            return "unknown"
        if state in ("clean", "unstable") and re.fullmatch(r"[0-9a-fA-F]{7,64}", head):
            return f"{state}@{head}"
        return state

    def _api_read(self, path: str, what: str, expect: type) -> tuple[object, str]:
        """`gh api <path>` as `(document, "")`, or `(None, why)` — why in GitHub's own words
        ("Not Found (HTTP 404)") — for the three reads `merge_gates` makes. NEVER SILENT: an
        answer its caller expected is still a line somebody can find."""
        import json as _json

        p = self._gh_read(["api", path], what)
        if p is None:
            return None, "gh did not answer"  # `_gh_read` already logged why
        if p.returncode != 0:
            why = (_redact(p.stderr or "").strip().removeprefix("gh: ")[-160:]
                   or f"gh exited {p.returncode}")
            log.info("could not %s: %s", what, why)
            return None, why
        try:
            document = _json.loads(p.stdout or "")
        except ValueError:
            document = None
        if not isinstance(document, expect):
            log.info("could not %s: gh answered something that is not the JSON %s expected",
                     what, expect.__name__)
            return None, "an answer that could not be understood"
        return document, ""

    def merge_gates(self, *, base: str) -> list[dict] | None:
        """The rules that gate every merge into `base`, typed like `pr_checks`' rows — ahead of
        any pull request (#184, `forge/base.py::merge_gates_of`). `None` when unreadable, and
        `GatesNotListed` RAISED, with the reason, when the listing is known to be incomplete.

        GITHUB HAS TWO MECHANISMS AND ONLY ONE IS OURS TO READ (#206). `rules/branches/<b>`
        answers the active RULESET rules to anybody with read access. CLASSIC branch protection
        — `branches/<b>/protection`, still what most existing repositories use — is shown only to
        a repository administrator, which this platform should not be. Reading the first alone
        answered `[]` for a branch requiring two approvals, and the doctor said "no gate on this
        repository needs a person": absence read as compliance. Measured 2026-09-19, read-only:

          - `branches/<b>` is readable by anybody who can read the repository, and
            `protection.enabled` is what says CLASSIC. `protected` cannot: it is `true` for a
            branch only a ruleset gates (this platform's own `main`, `enabled: false`). The
            summary carries classic's required status checks and nothing about its reviews.
          - `branches/<b>/protection` answers a non-admin 404 "Not Found" (a `repo`-scoped OAuth
            token, on every public repository tried; GitHub documents 403 "Resource not
            accessible by …" for a fine-grained or installation token without `Administration:
            read`) — and answers an ADMIN of a branch with no classic rules 404 "Branch not
            protected", which is an answer about the rules, not about the asker.
          - `rules/branches/<b>` answers `[]` for a branch that does not exist.

        SO: the rulesets, then the branch, and the administrator's read ONLY when the branch says
        classic rules may be there — a ruleset-only repository is never sent to be refused. A
        refusal is an expected answer: logged, never an error. What it leaves is a listing KNOWN
        TO BE INCOMPLETE, and that is given only when it already names a gate a person settles:
        every sentence built from it stays true, and a gate that was read stays named. With none
        in it, it would be read as "no gate needs a person" — the one claim it cannot carry — so
        the row says `GatesNotListed`, and why, in words the person reading can act on.

        Shape of a rule, recorded from a live repository: `[{type: "pull_request", parameters:
        {required_approving_review_count: 1, required_review_thread_resolution: true,
        require_code_owner_review: false}}, {type: "required_linear_history"}, …]`. The READABLE
        protection document is GitHub's documented one: nothing this was run against had one."""
        from beeverforge.adapters.forge.base import GatesNotListed

        where = f"{self.repo}@{base}"
        rules, said = self._api_read(f"repos/{self.repo}/rules/branches/{base}",
                                     f"list the rules of {where}", list)
        if rules is None:
            if re.search(r"\b(401|403)\b|bad credentials|not accessible", said, re.I):
                raise GatesNotListed("the credential may not read the base's rules")
            return None
        rows = _ruleset_gates(rules)

        branch, why = self._api_read(f"repos/{self.repo}/branches/{base}",
                                     f"read the branch {where}", dict)
        if branch is None:
            unseen = (f"the rulesets of '{base}' were read, but not whether the branch is also "
                      f"under classic branch protection ({why})")
        else:
            summary = branch.get("protection")
            summary = summary if isinstance(summary, dict) else {}
            classic = summary.get("enabled")
            if classic is False or (classic is not True and branch.get("protected") is not True):
                return rows  # no classic rules here: the rulesets are the whole listing
            protection, why = self._api_read(f"repos/{self.repo}/branches/{base}/protection",
                                             f"read the classic protection of {where}", dict)
            if protection is not None:
                return _named_once(rows + _classic_gates(protection))
            if why.startswith("Branch not protected"):
                return rows
            rows = _named_once(rows + _status_check_gates(summary.get("required_status_checks")))
            unseen = (f"'{base}' is a protected branch whose classic branch protection could not "
                      f"be read with this credential ({why}): GitHub shows it only to a "
                      "repository administrator, while the same rules set in a ruleset are "
                      "listed with read access")
        if any(row["kind"] == "process" for row in rows):
            return rows
        raise GatesNotListed(unseen)

    # ---- what a certificate reads (#356, `forge/base.py`'s three optional capabilities) ---------

    #: THE GRANTS THAT REACH `.github/workflows/`, in GitHub's two vocabularies: a classic token's
    #: or a CLI login's OAuth scope `workflow`, and an App's `workflows` permission, which has
    #: only one level. `repo` does not include it — a token without `workflow` is refused a push
    #: that touches a workflow file — so a certificate asks for exactly these two names.
    ci_write_permissions = frozenset({"workflow", "workflows:write"})

    def branch_protection(self, repo: str, branch: str) -> BranchProtection | None:
        """What protects `branch`, from GitHub's two mechanisms, and whether auto-merge is on.

        `rules/branches/<b>` ALONE IS NOT ENOUGH, whatever its name suggests. It answers the
        active RULESET rules, repository and organisation alike, to anybody with read access —
        and nothing about CLASSIC branch protection, which still guards most repositories: #206
        measured it answering `[]` for a branch that requires two approvals. So this reads the way
        `merge_gates` reads, and for the same measured reasons (its docstring has them): the
        rulesets first, then `branches/<b>`, whose `protection.enabled` says whether classic
        rules are there at all, and `branches/<b>/protection` only then — a document GitHub shows
        to a repository administrator alone, so its refusal is expected and leaves `None` in
        whatever the rulesets did not already settle.

        THE MAPPING, the same rule from either mechanism:

            pr_required          ruleset `pull_request`, or classic `required_pull_request_reviews`
            linear_history       ruleset `required_linear_history`, or classic
                                 `required_linear_history.enabled`
            force_push_blocked   ruleset `non_fast_forward`, or a classic protection whose
                                 `allow_force_pushes.enabled` is false (its default)
            auto_merge_enabled   the repository's `allow_auto_merge` (`repos/<o>/<r>`)

        A mechanism that sets a fact settles it; a fact neither sets is `False` only when BOTH
        were read. `allow_auto_merge` is a field GitHub may leave out for a credential that cannot
        administer the repository, and a field left out is `None`, never `False`.

        None when the rulesets themselves could not be read — the one read every other answer
        here builds on."""
        target = self._repo_or_self(repo)
        name = (branch or "").strip()
        if not target or not name:
            return None
        where = f"{target}@{name}"
        rules, _ = self._api_read(f"repos/{target}/rules/branches/{name}",
                                  f"list the rules of {where}", list)
        if rules is None:
            return None  # the read every other answer here builds on
        types = {str(r.get("type") or "") for r in rules if isinstance(r, dict)}
        said: dict[str, bool | None] = {
            "pr_required": True if "pull_request" in types else None,
            "linear_history": True if "required_linear_history" in types else None,
            "force_push_blocked": True if "non_fast_forward" in types else None,
        }
        classic = self._classic_protection(target, name, where)
        if classic is not None:
            for fact, value in classic.items():
                said[fact] = said[fact] or value
        settings, _ = self._api_read(f"repos/{target}", f"read the settings of {target}", dict)
        auto = (settings or {}).get("allow_auto_merge")
        return BranchProtection(**said, auto_merge_enabled=auto if isinstance(auto, bool) else None)

    def _classic_protection(self, target: str, name: str, where: str) -> dict[str, bool] | None:
        """The three facts as CLASSIC branch protection sets them — all `False` when the branch
        has none — or None when whether it has any, or what it says, could not be read."""
        off = {"pr_required": False, "linear_history": False, "force_push_blocked": False}
        summary_of, _ = self._api_read(f"repos/{target}/branches/{name}",
                                       f"read the branch {where}", dict)
        if summary_of is None:
            return None
        summary = summary_of.get("protection")
        summary = summary if isinstance(summary, dict) else {}
        enabled = summary.get("enabled")
        if enabled is False or (enabled is not True and summary_of.get("protected") is not True):
            return off
        protection, why = self._api_read(f"repos/{target}/branches/{name}/protection",
                                         f"read the classic protection of {where}", dict)
        if protection is None:
            return off if why.startswith("Branch not protected") else None

        def on(key: str) -> bool:
            value = protection.get(key)
            return value.get("enabled") is True if isinstance(value, dict) else False

        return {"pr_required": isinstance(protection.get("required_pull_request_reviews"), dict),
                "linear_history": on("required_linear_history"),
                "force_push_blocked": not on("allow_force_pushes")}

    def credential_permissions(self) -> frozenset[str] | None:
        """What the credential this row holds is granted, in GitHub's words — or None.

        TWO CREDENTIALS, TWO READS, and neither mints anything to ask:

          an App        `GET /app/installations/<id>` signed with the App's own JWT
                        (`github_app.installation_permissions`): its `permissions`, each as
                        `<name>:<level>` — `contents:write`, `workflows:write`. Asked of the
                        provider this row was built with, so it is the installation a job acts as.
          a token       the `X-OAuth-Scopes` header GitHub sends back on any call made with a
                        classic token or an OAuth login (`gh`'s own): `repo`, `workflow`. Read off
                        `GET /rate_limit`, which spends no rate limit.

        NONE FOR WHAT GITHUB DOES NOT PUBLISH. A fine-grained token and an installation token
        handed in as a value carry permissions, not scopes, and GitHub tells neither what they
        are; the header is then missing, or present and EMPTY. An empty header is not believed:
        "a classic token granted nothing" and "a token whose grants this header does not list"
        look the same in it, and only one of them would make a certificate's answer true."""
        from beeverforge.adapters.github_app import GitHubAppTokenProvider

        app = getattr(self._token_provider, "__self__", None)
        if isinstance(app, GitHubAppTokenProvider):
            granted = app.permissions()
            return (None if granted is None
                    else frozenset(f"{k}:{v}" for k, v in granted.items()))
        p = self._gh_read(["api", "--include", "rate_limit"], "read the credential's scopes")
        if p is None or p.returncode != 0:
            if p is not None:
                log.info("could not read the credential's scopes: %s", _redact(p.stderr)[-160:])
            return None
        for line in (p.stdout or "").splitlines():
            if not line.strip():
                break  # the headers end at the first blank line; the body is not read
            header, _, value = line.partition(":")
            if header.strip().lower() == "x-oauth-scopes":
                scopes = frozenset(s.strip() for s in value.split(",") if s.strip())
                return scopes or None
        log.info("GitHub listed no OAuth scopes for this credential: a fine-grained or an "
                 "installation token, whose permissions it does not publish to the token")
        return None

    def published_releases(self, url: str) -> list[str] | None:
        """The tags of the published releases of the repository `url` names — no draft and no
        pre-release, as GitHub lists them (`repos/<o>/<r>/releases`) — or None.

        ONLY A REPOSITORY ON THIS ROW'S HOST. A URL on another host is not this credential's to
        carry there (`authenticated_url`'s rule), and answering for it would read somebody else's
        forge with this one's token. Public releases are readable with any token."""
        import json as _json

        parts = urllib.parse.urlsplit((url or "").strip())
        path = [s for s in (parts.path or "").removesuffix(".git").split("/") if s]
        if parts.scheme != "https" or (parts.hostname or "").lower() != self._host() \
                or len(path) != 2:
            return None
        target = "/".join(path)
        p = self._gh_read(["api", f"repos/{target}/releases?per_page=100"],
                          f"list the releases of {target}")
        if p is None or p.returncode != 0:
            if p is not None:
                log.info("could not list the releases of %s: %s", target,
                         _redact(p.stderr)[-160:])
            return None
        try:
            rows = _json.loads(p.stdout or "")
        except ValueError:
            return None
        if not isinstance(rows, list):
            return None
        return [str(r["tag_name"]) for r in rows
                if isinstance(r, dict) and r.get("tag_name")
                and r.get("draft") is not True and r.get("prerelease") is not True]

    # ---- what the project delivered (#935) ------------------------------------------------------

    def budget(self):
        """The rate limit of the credential this forge holds — the tracker port's `Budget`, read
        the way the GitHub tracker row reads its own (`github_rate`); `BudgetUnreadable`
        propagates. The delivery read spends only what this can spare (`publication.
        pages_allowed`)."""
        from beeverforge.adapters.tracker import github_project

        return github_project.github_rate(self.token)

    def _graphql_page(self, query: str, connection: str, *, cursor: str, page_size: int,
                      what: str) -> tuple[list[dict], str] | None:
        """One GraphQL page of `repository.<connection>`: its nodes and the next cursor (`""` on
        the last page), or None when it could not be read — never an empty list for a failure."""
        import json as _json

        owner, _, name = self.repo.partition("/")
        args = ["api", "graphql", "-f", f"query={query}", "-f", f"owner={owner}",
                "-f", f"name={name}", "-F", f"first={max(1, min(int(page_size), 100))}"]
        if cursor:
            args += ["-f", f"after={cursor}"]
        p = self._gh_read(args, f"read the {what} of {self.repo}")
        if p is None or p.returncode != 0:
            if p is not None:
                log.warning("could not read the %s of %s (%s) — UNREADABLE, not empty", what,
                            self.repo, _redact(p.stderr or "")[-200:])
            return None
        try:
            answer = _json.loads(p.stdout or "{}")
        except ValueError:
            return None
        found = (((answer or {}).get("data") or {}).get("repository") or {}).get(connection)
        if not isinstance(found, dict) or not isinstance(found.get("nodes"), list):
            log.warning("GitHub answered no %s for %s (%s) — UNREADABLE, not empty", what,
                        self.repo, str((answer or {}).get("errors") or "")[:200])
            return None
        info = found.get("pageInfo") or {}
        more = bool(info.get("hasNextPage")) and bool(info.get("endCursor"))
        return ([n for n in found["nodes"] if isinstance(n, dict)],
                str(info.get("endCursor")) if more else "")

    def merged_change_requests(self, *, updated_since: str = "", cursor: str = "",
                               page_size: int = 50) -> ChangeRequestPage | None:
        """One page of this repository's MERGED pull requests, newest-updated first
        (`ChangeRequestsReadable`, #935): ONE GRAPHQL REQUEST, never the search API, whose quota
        is narrower and shared with every job. `pullRequests` takes no `since`, so the page is cut
        at the first one updated before `updated_since` and the pass ends there — everything after
        it in this order is older still. The work item is read off the description
        (`base.closed_work_item`); the description itself is never kept."""
        read = self._graphql_page(_MERGED_QUERY, "pullRequests", cursor=cursor,
                                  page_size=page_size, what="merged pull requests")
        if read is None:
            return None
        nodes, after = read
        items: list[ChangeRequest] = []
        for node in nodes:
            stamp = str(node.get("updatedAt") or "")
            if updated_since and stamp < updated_since:
                return ChangeRequestPage(items=items, cursor="")
            if node.get("number") and node.get("mergedAt"):
                items.append(ChangeRequest(ref=str(node["number"]), merged_at=str(node["mergedAt"]),
                                           work_item=closed_work_item(str(node.get("body") or "")),
                                           updated_at=stamp))
        return ChangeRequestPage(items=items, cursor=after)

    def cut_releases(self, *, updated_since: str = "", cursor: str = "",
                     page_size: int = 50) -> ReleasePage | None:
        """One page of this repository's releases, newest-created first (`ReleasesReadable`,
        #935). A DRAFT WAS NEVER CUT and is left out; a pre-release was, and its version says so.
        The version is the tag without a leading `v` before a digit (`v1.2.0` → `1.2.0`); the
        moment it was cut is `publishedAt`. Releases are ordered by creation, so the pass's
        watermark is the creation stamp — and a DRAFT KEEPS ITS CREATION STAMP WHEN IT IS
        PUBLISHED, so the page names the oldest draft it met (`hold`) and the watermark is held
        there until it is published. A release edited after it was cut (a retag) is not read
        again: GitHub orders releases by creation or name only."""
        read = self._graphql_page(_RELEASES_QUERY, "releases", cursor=cursor,
                                  page_size=page_size, what="releases")
        if read is None:
            return None
        nodes, after = read
        items: list[Release] = []
        drafts: list[str] = []
        for node in nodes:
            stamp = str(node.get("createdAt") or "")
            if updated_since and stamp < updated_since:
                after = ""
                break
            tag = str(node.get("tagName") or "")
            if tag and node.get("isDraft") is not True and node.get("publishedAt"):
                items.append(Release(ref=tag, cut_at=str(node["publishedAt"]),
                                     version=re.sub(r"^[vV](?=\d)", "", tag), updated_at=stamp))
            elif node.get("isDraft") is True and stamp:
                drafts.append(stamp)
        return ReleasePage(items=items, cursor=after, hold=min(drafts) if drafts else "")

    def _repo_of_pr(self, pr: str) -> str:
        """The repository a pull request lives in: the one its URL names, else the configured one
        (C-18). For the ops that are NOT `gh pr …` — which resolves a URL itself — and so would
        otherwise act on a same-numbered pull request, or the runs, of the DEFAULT repository.

        THE HOST IS NOT COMPARED (#163): reading github.com alone sent every pull request of a
        GitHub Enterprise Server to the default repository, the mistake this method is here for."""
        named = re.match(r"(?:https?://)?[^/\s]+/([^/]+/[^/]+)/pull/", pr)
        return named.group(1) if named else self.repo

    def update_branch(self, *, pr: str) -> bool:
        """Bring a BEHIND PR branch up to date with its base so auto-merge can proceed (the
        self-heal for busy-main starvation: other developers keep advancing main, our single
        PR falls behind). Uses GitHub's update-branch API. Best-effort — True if accepted.

        THE REPO COMES FROM THE URL when the PR is one (C-18): every sibling op hands `pr` to
        the gh CLI, which resolves owner/repo from a URL itself — this is the one op composed
        as a REST path, and `self.repo` here silently updated a same-numbered PR in the DEFAULT
        repo when the card lived in another."""
        num = pr.rstrip("/").rsplit("/", 1)[-1]
        repo = self._repo_of_pr(pr)
        p = self._gh(["api", "--method", "PUT",
                      f"repos/{repo}/pulls/{num}/update-branch"])
        return p.returncode == 0

    def disable_auto_merge(self, *, pr: str) -> None:
        """Disarm a previously-armed `--auto` merge (best-effort). Used when the CI-repair
        pass introduced a gate suppression: the change must go to a human, so auto-merge must
        NOT fire when CI next goes green. A no-op if auto-merge wasn't armed."""
        self._gh(["pr", "merge", pr, "--repo", self.repo, "--disable-auto"])

    _ARMING_QUERY = (
        "query($owner: String!, $name: String!, $number: Int!) { viewer { login }"
        " repository(owner: $owner, name: $name) { pullRequest(number: $number) {"
        " state autoMergeRequest { enabledBy { login } } } } }")

    def auto_merge_armed(self, *, pr: str):
        """Whether `--auto` is armed on `pr`, by whom, and whether it is still open
        (`base.arming_of`). RAISES when it cannot be read: unread is never "not armed".

        THE PULL REQUEST'S OWN STATE, NEVER AN EXIT CODE: `gh pr merge --disable-auto` exits
        non-zero both for a pull request nothing armed and for one it could not disarm. Ours is
        the account that armed it being this credential's own (`viewer`), compared without the
        `[bot]` suffix one of the two spellings carries."""
        import json as _json

        from beeverforge.adapters.forge.base import Arming

        owner, _, name = self._repo_of_pr(pr).partition("/")
        number = pr.rstrip("/").rsplit("/", 1)[-1].lstrip("#")
        if not (owner and name and number.isdigit()):
            raise RuntimeError(f"`{pr}` does not name a pull request on GitHub")
        got = self._gh_read(["api", "graphql", "-f", f"query={self._ARMING_QUERY}",
                             "-f", f"owner={owner}", "-f", f"name={name}",
                             "-F", f"number={number}"], "read whether a merge is armed")
        if got is None or got.returncode != 0:
            why = _redact((got.stderr if got is not None else "") or "").strip()[-160:]
            raise RuntimeError(f"GitHub did not say whether a merge is armed on {pr}"
                               + (f" ({why})" if why else ""))
        try:
            data = _json.loads(got.stdout or "")["data"]
            node = data["repository"]["pullRequest"]
            state, request = str(node["state"]), node["autoMergeRequest"]
            me = str((data.get("viewer") or {}).get("login") or "")
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError(f"GitHub's answer about {pr} could not be read ({exc})") from exc
        if not state:
            raise RuntimeError(f"GitHub's answer about {pr} names no state")
        by = str(((request or {}).get("enabledBy") or {}).get("login") or "")
        return Arming(armed=bool(request),
                      ours=bool(request) and bool(me)
                      and by.removesuffix("[bot]") == me.removesuffix("[bot]"),
                      by=by if request else "", is_open=state == "OPEN")

    def _checks_json(self, pr: str, fields: str, *, required: bool) -> list[dict]:
        """`gh pr checks --json <fields>` as rows — `[]` when nothing is there, RAISING when the
        answer could not be read. One reader for the aggregate and for the rows, so the two
        cannot come to disagree about what an empty answer means (#184)."""
        import json as _json

        # `gh pr checks` normalizes check-runs AND status-contexts into a single `bucket`
        # (pass/fail/pending/skipping/cancel); it exits non-zero when checks fail/pend, so
        # parse stdout regardless of returncode. No checks → gh writes a message to stderr.
        # `--required` scopes to the checks that actually GATE the merge, so the CI-repair
        # loop reacts to the same failures `--auto` blocks on — a flaky ADVISORY check (e.g.
        # a non-required e2e) never triggers a spurious repair (ADR-0004).
        if self._no_actions_read:
            return self._checks_without_the_workflow(pr, required=required)
        p = self._gh(["pr", "checks", pr, "--repo", self.repo,
                      *(["--required"] if required else []), "--json", fields])
        if not (p.stdout or "").strip():
            # TWO different sentences mean "nothing gates this merge", and only one was known:
            # "no checks reported" (a repo with no CI at all) and "no REQUIRED checks reported" —
            # a repo WITH workflows but WITHOUT branch protection, which is the commonest real
            # client shape there is. The moment fx-jira gained its ci.yml (F-02, 2026-08-05),
            # every status poll raised, the activity retried forever, and the merge watch died
            # on a repo that was perfectly healthy. CI existing does not mean CI is REQUIRED.
            stderr = (p.stderr or "").lower()
            if "no checks" in stderr or "no required checks" in stderr:
                return []
            if "resource not accessible" in stderr and "workflowrun" in stderr:
                self._no_actions_read = True
                _say_no_actions_read(pr)
                return self._checks_without_the_workflow(pr, required=required)
            raise self._failure(p, f"gh pr checks failed: {_redact(p.stderr)}")
        try:
            checks = _json.loads(p.stdout)
        except ValueError as exc:
            raise RuntimeError("gh pr checks returned malformed JSON") from exc
        return [c for c in checks if isinstance(c, dict)] if isinstance(checks, list) else []

    def _checks_without_the_workflow(self, pr: str, *, required: bool) -> list[dict]:
        """`_checks_json`'s rows for an App that may not read Actions (#963): every field but
        `workflow`, which is what GitHub refuses.

        A CHECK RUN AGAIN COUNTS ONCE, its newest run in the suite. `gh` keeps one per name,
        workflow and event; the workflow is unknown here, so two suites of one name are two rows:
        they may be two workflows, and a green one must not hide a red one."""
        import json as _json

        repo = self._repo_of_pr(pr)
        owner, _, name = repo.partition("/")
        number = pr.rstrip("/").rsplit("/", 1)[-1]
        if not (owner and name and number.isdigit()):
            raise RuntimeError(f"gh pr checks failed: `{pr}` does not name a pull request")
        nodes: list[dict] = []
        after = ""
        while True:
            p = self._gh(["api", "graphql", "-f", f"query={_CHECKS_QUERY}", "-f", f"owner={owner}",
                          "-f", f"name={name}", "-F", f"number={number}",
                          *(["-f", f"after={after}"] if after else [])])
            if p.returncode != 0:
                raise self._failure(p, f"the checks could not be read: {_redact(p.stderr)}")
            try:
                commits = _json.loads(p.stdout)["data"]["repository"]["pullRequest"]["commits"]
                rollup = commits["nodes"][0]["commit"]["statusCheckRollup"]
                if rollup is None:
                    break  # nothing has reported on this commit
                nodes += [n for n in rollup["contexts"]["nodes"] if isinstance(n, dict)]
                page = rollup["contexts"]["pageInfo"]
                after = str(page["endCursor"] or "") if page["hasNextPage"] else ""
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                raise RuntimeError("GitHub answered something that is not the pull request's "
                                   f"checks ({type(exc).__name__})") from None
            if not after:
                break
        newest: dict[tuple[str, str], dict] = {}
        for n in nodes:
            key = (str(n.get("name") or n.get("context") or ""),
                   str((n.get("checkSuite") or {}).get("id") or ""))
            if key not in newest or str(n.get("startedAt") or "") > str(
                    newest[key].get("startedAt") or ""):
                newest[key] = n
        rows = []
        for (check, _suite), n in newest.items():
            if required and n.get("isRequired") is not True:
                continue
            state = str(n.get("state") or (n.get("conclusion") if n.get("status") == "COMPLETED"
                                           else n.get("status")) or "")
            rows.append({"name": check, "state": state, "bucket": _BUCKETS.get(state, "pending"),
                         "link": str(n.get("detailsUrl") or n.get("targetUrl") or ""),
                         "description": str(n.get("description") or "")})
        return rows

    def unread_checks(self, checkout: Path) -> str:
        """`forge/base.py::unread_checks_of`: what this App's missing Actions: Read costs a
        repository with workflows, or "". A token's scopes do not name this permission, and
        grants that could not be read are not a missing one."""
        granted = self.credential_permissions() if any(
            (checkout / ".github" / "workflows").glob("*.y*ml")) else None
        if granted is None or not any(g.startswith("checks:") for g in granted):
            return ""
        return "" if any(g.startswith("actions:") for g in granted) else _NO_ACTIONS_READ

    def pr_ci_status(self, *, pr: str) -> str:
        """The port's word (`forge/base.py`): `failure` | `pending` | `success` over the REQUIRED
        checks, a skipped one satisfied — and where none is required, `advisory` when checks ran
        and `none` when nothing did (#184). F-02's repository — workflows, and no branch
        protection — said `none`, the word for a pull request nothing has looked at."""
        verdict = _ci_status_from_checks(self._checks_json(pr, "bucket", required=True),
                                         required=True)
        if verdict != "none":
            return verdict
        ran = _ci_status_from_checks(self._checks_json(pr, "bucket", required=False))
        return "none" if ran == "none" else "advisory"

    def pr_checks(self, *, pr: str) -> list[dict]:
        """Every check on the PR as {name, bucket, state, blocking, kind, url} — the rows the
        panel draws (which of lint/vitest/e2e/pg_integration/… ran and how they landed) and the
        rows the core's one table decides on (#184, `contracts/checks.py`). Empty on none.

        `blocking` IS `--required`, ASKED ONCE MORE. `gh` has no per-row "required" field, so the
        required names are a second read; a repository with workflows and no branch protection
        answers "no required checks" there, and every row is then advisory — F-02, said per row.

        `kind` IS WHAT THIS ROW CAN HONESTLY TELL. A check that carries a `workflow` is one of
        this repository's own GitHub Actions runs: a change to the code can turn it green, and
        `failed_ci_logs` can read why it is red. A status some other app posted (another CI, a
        CLA or DCO bot) carries none, and whether it is about the code is not something GitHub
        says — so it is `unknown`, and the core repairs it only when there is a log to act on.
        An App without Actions: Read is not told any check's workflow, so every row is `unknown`
        there (#963), and the log says once per pull request what that costs.

        RAISES WHEN THE ANSWER COULD NOT BE READ, where it used to answer `[]`: an unreadable gate
        is not "no checks" now that a decision is made from these rows. The panel's reader
        already degrades an exception to "no checks shown"."""
        rows = self._checks_json(pr, "name,bucket,state,link,workflow,description", required=False)
        if not rows:
            return []
        required = {r.get("name") for r in self._checks_json(pr, "name", required=True)}
        out = [
            {"name": r.get("name"), "bucket": r.get("bucket"), "state": r.get("state"),
             "blocking": r.get("name") in required,
             "kind": "code" if str(r.get("workflow") or "").strip() else "unknown",
             "url": str(r.get("link") or "")}
            for r in rows
        ]
        said = {r.get("name"): str(r.get("description") or "").strip().lower() for r in rows}
        self._described = {(str(r.get("name") or ""), str(r.get("link") or "")): d
                           for r in rows if (d := str(r.get("description") or "").strip())}
        for row in out:
            declared = self.declared_checks.get(row["name"])
            if declared is not None:
                # A DECLARED CHECK'S FINDINGS ARE A COMMENT: it is about the code, and its link is
                # not a run to read a log from or to re-run (`_failing_runs`)
                row["kind"], row["declared"] = "code", True
                # …AND IT SAYS WHEN THE REVIEW REACHED NO VERDICT (#1206): the project's own words
                # for it, matched on the status's description — or on the title of a check run,
                # which has no description (`gh pr checks` answers "" for it)
                words = {str(w).strip().lower() for w in getattr(declared, "inconclusive", [])}
                told = said.get(row["name"]) or ""
                if words and not told and row["bucket"] == "fail":
                    of = (str(row["name"] or ""), row["url"])
                    told = self.check_reasons(pr=pr, checks=[of]).get(of, ("", False))[0]
                row["inconclusive"] = bool(told) and told.strip().lower() in words
        return out

    def check_reasons(self, *, pr: str, checks: Sequence[tuple[str, str]],
                      ) -> dict[tuple[str, str], tuple[str, bool]]:
        """What `contracts/checks.py::say_why` asks: why each of `checks` failed, by its name and
        link, and whether it never started.

        ONE REQUEST AT MOST, and none for a status, whose description came with `pr_checks`, nor
        for a check already read (`_REASONS`). A check past the first hundred is not answered.

        NEVER STARTED is an Actions job GitHub ended before its first step: an account that is
        locked, a runner nobody gave it, a newer run that took its place. Said only while GitHub
        still knows the steps (`_STEPS_KEPT_DAYS`), and never of another app's check, which has
        none.

        RAISES `RuntimeError` WHEN GITHUB COULD NOT BE READ: that is not "it gives no reason"."""
        import json as _json

        now = self.clock()
        found: dict[tuple[str, str], tuple[str, bool]] = {}
        for of in checks:
            read_at, kept = _REASONS.get((pr, *of)) or (0.0, None)
            if of in self._described:
                found[of] = (self._described[of], False)
            elif kept is not None and (now - read_at < _REASONS_KEPT_SECONDS
                                       or (kept[0] and self._is_a_job(of[1]))):
                found[of] = kept
        if all(of in found for of in checks):
            return found
        owner, _, name = self._repo_of_pr(pr).partition("/")
        number = pr.rstrip("/").rsplit("/", 1)[-1]
        if not (owner and name and number.isdigit()):
            raise RuntimeError(f"`{pr}` does not name a pull request")
        steps = "" if self._no_actions_read else " steps(first: 1) { totalCount }"
        try:
            got = self._gh(["api", "graphql", "-f",
                            f"query={_REASONS_QUERY.replace('{steps}', steps)}",
                            "-f", f"owner={owner}", "-f", f"name={name}",
                            "-F", f"number={number}"], timeout=_REASONS_WITHIN)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"GitHub did not answer in {_REASONS_WITHIN} s") from None
        if got.returncode != 0:
            raise self._failure(got, "GitHub did not say why the checks failed: "
                                     f"{_redact(got.stderr).strip()[-160:]}")
        try:
            commits = _json.loads(got.stdout)["data"]["repository"]["pullRequest"]["commits"]
            rollup = commits["nodes"][0]["commit"]["statusCheckRollup"] or {"contexts": {}}
            nodes = [n for n in rollup["contexts"].get("nodes") or [] if isinstance(n, dict)]
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
            raise RuntimeError("GitHub answered something that is not the pull request's checks "
                               f"({type(exc).__name__})") from None
        for n in nodes:
            of = (str(n.get("name") or n.get("context") or ""),
                  str(n.get("detailsUrl") or n.get("targetUrl") or ""))
            if of in checks and of not in found:
                found[of] = self._why_it_failed(n)
                _REASONS[(pr, *of)] = (now, found[of])
        return found

    @staticmethod
    def _is_a_job(link: str) -> bool:
        return bool(_ACTIONS_JOB.match(github_host.path_here(link)))

    def _why_it_failed(self, node: dict) -> tuple[str, bool]:
        """`(the reason GitHub gives for one failed check, or "", whether it never started)`."""
        own = next((said for key in ("title", "summary", "description")
                    if (said := str(node.get(key) or "").strip())), "")
        notes = [str(a.get("message") or "").strip()
                 for a in (node.get("annotations") or {}).get("nodes") or []
                 if isinstance(a, dict) and a.get("annotationLevel") == "FAILURE"]
        notes.sort(key=lambda note: not note or bool(_ONLY_AN_EXIT.match(note)))
        try:
            age = self.clock() - datetime.fromisoformat(
                str(node.get("completedAt") or "").replace("Z", "+00:00")).timestamp()
        except ValueError:
            age = float("inf")          # not known to be recent: the steps prove nothing
        never = (not own and (node.get("steps") or {}).get("totalCount") == 0
                 and age < _STEPS_KEPT_DAYS * 86400
                 and self._is_a_job(str(node.get("detailsUrl") or "")))
        return own or next(iter(notes), ""), never

    def check_findings(self, *, pr: str, name: str) -> str:
        """The body of the newest PR comment that starts with `name`'s declared marker and names
        the head commit, redacted — `""` when there is none (see `check_findings_why`)."""
        return self.check_findings_why(pr=pr, name=name)[0]

    def check_findings_why(self, *, pr: str, name: str) -> tuple[str, str]:
        """`(findings, "")`, or `("", why there are none)` — for a check the project declared.

        Which comment counts is `base.findings_for_the_head`'s. `gh` gives a comment no `updatedAt`
        (gh 2.102.0), so the newest is the newest created.

        RAISES `RuntimeError` WHEN GITHUB COULD NOT BE READ: an unreadable forge is not "no
        findings", and the caller names it as what it is."""
        import json as _json

        declared = self.declared_checks.get(name)
        marker = str(getattr(declared, "marker", "") or "")
        author = str(getattr(declared, "author", "") or "")
        if not marker or not author:
            return "", f"no place is declared for the findings of '{name}'"
        got = self._gh_read(["pr", "view", pr, "--repo", self._repo_of_pr(pr),
                             "--json", "headRefOid,comments"], "read the pull request's comments")
        if got is None or got.returncode != 0:
            why = _redact((got.stderr if got is not None else "") or "").strip()[-160:]
            raise RuntimeError(f"GitHub did not list the comments on {pr}"
                               + (f" ({why})" if why else ""))
        try:
            node = _json.loads(got.stdout or "")
            head = str(node["headRefOid"] or "")
            comments = node["comments"] or []
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError(f"GitHub answered something that is not the pull request's "
                               f"comments ({type(exc).__name__})") from None
        text, why = findings_for_the_head(
            [Published(author=_login_of(c), body=str(c.get("body") or ""),
                       at=str(c.get("createdAt") or "")) for c in comments if isinstance(c, dict)],
            marker=marker, author=author, head=head,
            theirs=lambda c: _same_login(c.author, author))
        return _redact(text), why

    def pr_head_sha(self, *, pr: str) -> str:
        """The SHA of the pull request's HEAD commit (#1200, `forge/base.py::head_sha_of`), or ""
        when the read failed: `gh pr view --json headRefOid`."""
        repo = self._repo_of_pr(pr)
        got = self._gh_read(["pr", "view", pr, "--repo", repo, "--json", "headRefOid",
                             "-q", ".headRefOid"], "read the head of the pull request")
        sha = (got.stdout or "").strip() if got is not None and got.returncode == 0 else ""
        return sha if re.fullmatch(r"[0-9a-fA-F]{7,64}", sha) else ""

    def pr_head_check(self, *, pr: str, check: str, head: str = "") -> str:
        """How the check named `check` stands on the HEAD commit of `pr` (#1200,
        `forge/base.py::head_check_of`): success | failure | pending | absent | unreadable.

        THE HEAD, READ FIRST AND ASKED BY SHA, so a pass on an older commit of the branch is
        `absent` here and never `success`. With `head`, that commit is asked and the pull request
        is not read again: the caller pins its merge to it. Statuses and check runs are both read,
        because a project's review may report either; a failed read of any of them is
        `unreadable`."""
        repo = self._repo_of_pr(pr)
        sha = head or self.pr_head_sha(pr=pr)
        if not re.fullmatch(r"[0-9a-fA-F]{7,64}", sha):
            return "unreadable"
        statuses, _ = self._api_read(f"repos/{repo}/commits/{sha}/statuses?per_page=100",
                                     "read the statuses of the head commit", list)
        runs, _ = self._api_read(f"repos/{repo}/commits/{sha}/check-runs?per_page=100",
                                 "read the check runs of the head commit", dict)
        if not isinstance(statuses, list) or not isinstance(runs, dict):
            return "unreadable"
        # NEWEST FIRST: the first status of a context is the one that stands.
        for row in statuses:
            if isinstance(row, dict) and row.get("context") == check:
                return {"success": "success", "pending": "pending"}.get(
                    str(row.get("state")), "failure")
        for row in runs.get("check_runs") or []:
            if isinstance(row, dict) and row.get("name") == check:
                if row.get("status") != "completed":
                    return "pending"
                return "success" if row.get("conclusion") == "success" else "failure"
        return "absent"

    def pr_body(self, *, pr: str, repo: str = "") -> str | None:
        """`gh pr view --json body` — the description, or None when the read failed.

        NONE AND "" ARE DIFFERENT ANSWERS, exactly as they are for `pr_diff` one method down: a
        pull request may genuinely have an empty description, and amending from a failed read
        would publish a body assembled out of nothing over whatever is really there."""
        got = self._gh(["pr", "view", pr, "--repo", repo or self.repo, "--json", "body",
                        "-q", ".body"])
        if got.returncode != 0:
            log.warning("could not read the description of %s (%s)", pr,
                        (got.stderr or "").strip()[:160])
            return None
        # `-q .body` prints the field and a trailing newline; an empty description prints just
        # that newline, which is "" and not None.
        return (got.stdout or "").rstrip("\n")

    def set_pr_body(self, *, pr: str, body: str, repo: str = "") -> bool:
        """`gh pr edit --body-file -`, the text on stdin — True when the forge took it."""
        done = self._write(["pr", "edit", pr, "--repo", repo or self.repo], body=body)
        if done.returncode != 0:
            log.warning("could not update the description of %s (%s)", pr,
                        (done.stderr or "").strip()[:160])
            return False
        return True

    #: One page of each. A pull request with a hundred open threads is not one a single pass can
    #: answer, and the pass says how many it carried.
    _COMMENTS_QUERY = (
        "query($owner: String!, $name: String!, $number: Int!) {"
        " repository(owner: $owner, name: $name) { pullRequest(number: $number) {"
        " reviewThreads(first: 100) { nodes { id isResolved path line"
        " comments(first: 50) { totalCount nodes { author { __typename login } body url"
        " viewerDidAuthor createdAt } } } }"
        " reviews(last: 100) { nodes { author { __typename login } body state url"
        " viewerDidAuthor submittedAt } }"
        " } } }")

    def review_comments(self, *, pr: str) -> list[ReviewComment]:
        """What people wrote on `pr` that still stands (#330, `forge/base.py::review_comments_of`).

        TWO KINDS, BOTH ASKED OF GITHUB'S OWN STATE:
          · every comment in a thread nobody has resolved;
          · the body of a person's latest review, while that review requests changes. A later
            approval or a dismissal withdraws it, as it does on the pull request's own page.
        A review that only commented has no state that says whether it was answered, so its body
        is not carried. NEVER WHAT THE PLATFORM WROTE (`_the_platforms`): its own review is fed
        back by the blocking review loop, and its notes are not a person's."""
        repo = self._repo_of_pr(pr)
        owner, _, name = repo.partition("/")
        number = pr.rstrip("/").rsplit("/", 1)[-1]
        if not (owner and name and number.isdigit()):
            raise CommentsNotListed(f"`{pr}` does not name a pull request on GitHub")
        got = self._gh_read(["api", "graphql", "-f", f"query={self._COMMENTS_QUERY}",
                             "-f", f"owner={owner}", "-f", f"name={name}",
                             "-F", f"number={number}"], "list the review comments")
        if got is None or got.returncode != 0:
            why = _redact((got.stderr if got is not None else "") or "").strip()[-160:]
            raise CommentsNotListed(
                f"GitHub did not list the review comments on {pr}" + (f" ({why})" if why else ""))
        import json as _json

        try:
            node = _json.loads(got.stdout or "")["data"]["repository"]["pullRequest"]
            threads = node["reviewThreads"]["nodes"]
            reviews = node["reviews"]["nodes"]
        except (ValueError, KeyError, TypeError) as exc:
            raise CommentsNotListed(
                f"GitHub answered something that is not the pull request's review threads "
                f"({type(exc).__name__})") from None
        out: list[ReviewComment] = []
        for thread in threads:
            if thread.get("isResolved"):
                continue
            said = (thread.get("comments") or {}).get("nodes") or []
            # a thread longer than what was read may hold a person's words further on (#1273)
            whole = int((thread.get("comments") or {}).get("totalCount") or 0) <= len(said)
            for c in said:
                if (_the_platforms(c, "createdAt")
                        or not str(c.get("body") or "").strip()):
                    continue
                out.append(ReviewComment(
                    author=str((c.get("author") or {}).get("login") or "someone"),
                    body=str(c["body"]), path=str(thread.get("path") or ""),
                    line=int(thread.get("line") or 0), url=str(c.get("url") or ""),
                    thread=str(thread.get("id") or ""),
                    bot=whole and (c.get("author") or {}).get("__typename") == "Bot"))
        standing: dict[str, dict] = {}
        for r in reviews:  # oldest first: a person's later review replaces their earlier one
            who = str((r.get("author") or {}).get("login") or "")
            if (_the_platforms(r, "submittedAt") or not who
                    or r.get("state") == "COMMENTED"):
                continue
            standing[who] = r
        for who, r in standing.items():
            if r.get("state") == "CHANGES_REQUESTED" and str(r.get("body") or "").strip():
                out.append(ReviewComment(author=who, body=str(r["body"]),
                                         url=str(r.get("url") or "")))
        return out

    _THREAD_QUERY = (
        "query($thread: ID!) { node(id: $thread) { ... on PullRequestReviewThread { isResolved"
        " pullRequest { number repository { nameWithOwner } }"
        " comments(last: 100) { nodes { body viewerDidAuthor } } } } }")
    _REPLY = (
        "mutation($thread: ID!, $body: String!) { addPullRequestReviewThreadReply("
        "input: {pullRequestReviewThreadId: $thread, body: $body}) { comment { id } } }")
    _RESOLVE = (
        "mutation($thread: ID!) { resolveReviewThread(input: {threadId: $thread})"
        " { thread { isResolved } } }")

    def reply_to_thread(self, *, pr: str, thread: str, body: str) -> bool:
        """`forge/base.py::reply_to_thread_of` (#1272). GitHub keeps every reply it is sent, so
        the thread is read first, and one that already carries this text from this credential is
        left as it is."""
        body = marked(body).strip()
        if not body:
            raise ThreadActFailed("an empty reply was asked for")
        said_before = body
        body = platform_mark.signed(body)
        found = self._thread(pr, thread)
        if any(c.get("viewerDidAuthor") is True
               and platform_mark.unsigned(
                   str(c.get("body") or "").replace("\r\n", "\n").strip()) == said_before
               for c in (found.get("comments") or {}).get("nodes") or [] if isinstance(c, dict)):
            return True
        said = self._thread_call(self._REPLY, "reply on", thread=thread, body=body)
        if not ((said.get("addPullRequestReviewThreadReply") or {}).get("comment") or {}).get("id"):
            raise ThreadActFailed("GitHub did not say the reply was written")
        return True

    def resolve_thread(self, *, pr: str, thread: str) -> bool:
        """`forge/base.py::resolve_thread_of` (#1272), done only when GitHub says the thread is
        resolved."""
        if self._thread(pr, thread).get("isResolved") is True:
            return True
        said = self._thread_call(self._RESOLVE, "resolve", thread=thread)
        now = (said.get("resolveReviewThread") or {}).get("thread") or {}
        if now.get("isResolved") is not True:
            raise ThreadActFailed("GitHub did not say the thread is resolved")
        return True

    def _thread(self, pr: str, thread: str) -> dict:
        """The review thread, when it is one of `pr`'s. An id alone names a thread of any pull
        request this credential reaches, and nothing but this read says whose it is."""
        found = self._thread_call(self._THREAD_QUERY, "read", thread=thread).get("node")
        of = (found.get("pullRequest") or {}) if isinstance(found, dict) else {}
        repo = str((of.get("repository") or {}).get("nameWithOwner") or "")
        number = pr.rstrip("/").rsplit("/", 1)[-1]
        if (repo.lower(), str(of.get("number") or "")) != (self._repo_of_pr(pr).lower(), number):
            raise ThreadActFailed(f"it is not a review thread of {pr}")
        return found

    def _thread_call(self, query: str, what: str, **fields: str) -> dict:
        """The `data` of one GraphQL call about a thread, or `ThreadActFailed` with GitHub's
        reason."""
        import json as _json

        got = self._gh_read(["api", "graphql", "-f", f"query={query}",
                             *(a for k, v in fields.items() for a in ("-f", f"{k}={v}"))],
                            f"{what} a review thread")
        if got is None or got.returncode != 0:
            why = _redact((got.stderr if got is not None else "") or "").strip()[-200:]
            raise ThreadActFailed(f"GitHub did not {what} the thread"
                                  + (f" ({why})" if why else ""))
        try:
            said = _json.loads(got.stdout or "")["data"]
        except (ValueError, KeyError, TypeError):
            said = None
        if not isinstance(said, dict):
            raise ThreadActFailed("GitHub answered something that is not a review thread")
        return said

    def pr_diff(self, *, pr: str, repo: str = "", max_chars: int = 60000) -> str | None:
        """`gh pr diff` — the changes themselves, or None when the read failed.

        NONE AND "" ARE DIFFERENT ANSWERS. `gh` exits non-zero when it cannot see the pull request
        (no credential, wrong repo, rate limit); it exits ZERO with empty output for a pull request
        that genuinely changes nothing. Reporting the first as the second tells a reader their diff
        is empty when the platform simply could not look.
        """
        got = self._gh(["pr", "diff", pr, "--repo", repo or self.repo])
        if got.returncode != 0:
            log.warning("could not read the diff of %s (%s)", pr,
                        (got.stderr or "").strip()[:160])
            return None
        return _truncated(_redact(got.stdout or ""), max_chars)

    def failed_ci_logs(self, *, pr: str, max_chars: int = 0) -> str:
        """The failing log of the red REQUIRED checks that are workflow runs of the pull request's
        own repository — read from the run each of them links to, and from nothing else (#184).

        IT READ THE TWO NEWEST FAILED RUNS ON THE HEAD BRANCH: of any workflow, required or not,
        red for this failure or another. While the log was only a repair's input that cost a noisy
        brief. Since the log is what makes a red check repairable at all, a failed run of some
        other workflow made a required commit STATUS — a CI this forge cannot read, a CLA bot —
        look like a build with a failure to fix, and gave a red required build another run's log.

        So the runs read are the ones the failing blocking `code` rows of `pr_checks` link to: the
        rows the verdict is red for, the way the Azure sibling reads the builds its red policy
        evaluations name. A status or another app's check run has no run here, and a status's link
        — whatever the app that posted it wrote — is never followed. Empty when no such row is red,
        or none of their runs has a failing log; the core reads that as "nothing to act on".

        THE RUNS OF THE PULL REQUEST'S OWN REPOSITORY (C-18): `gh run` does not resolve a URL, and
        a link to another repository's run is not this pull request's check. The first two such
        runs are read; `rerun_failed` re-runs the same runs, chosen by the same `_failing_runs`,
        and of those only the ones whose log `_failing_log` reads here too."""
        repo = self._repo_of_pr(pr)
        try:
            rows = self.pr_checks(pr=pr)
        except RuntimeError as exc:
            # Every run read below is named by these rows, so an unreadable answer would come out
            # as "no failing log" — which asks a person instead of repairing, and says why here.
            log.warning("could not read the checks of %s to collect their logs (%s)",
                        pr, str(exc)[:160])
            return ""
        chunks: list[str] = []
        for rid in self._failing_runs(repo, rows)[0]:
            text, _why_not = self._failing_log(repo, rid)
            if text:
                chunks.append(text)
        return error_anchored_excerpt(_redact("\n".join(chunks)), max_chars or ci_log_max())

    def failed_steps(self, *, pr: str) -> list[str]:
        """The failed steps of the runs whose log `failed_ci_logs` reads, by name: the second column
        of every line `gh run view --log-failed` prints (`job<TAB>step<TAB>text`)."""
        repo = self._repo_of_pr(pr)
        names: list[str] = []
        for rid in self._failing_runs(repo, self.pr_checks(pr=pr))[0]:
            text, why_not = self._failing_log(repo, rid)
            if why_not:
                raise RuntimeError(f"the failing log of run {rid} {why_not}")
            names += [line.split("\t", 2)[1] for line in text.splitlines()
                      if line.count("\t") >= 2]
        return list(dict.fromkeys(names))

    def _failing_log(self, repo: str, rid: str) -> tuple[str, str]:
        """`(the failing log of run rid, "")` when it reads, else `("", why not)`: one definition
        of "the log of this run was read", for `failed_ci_logs` and `rerun_failed` (#756).

        "COULD NOT BE READ" AND "WAS EMPTY" ARE TOLD APART (lesson §2): `gh run view --log-failed`
        exits non-zero for a log it could not fetch (expired, not yet archived, a 404), and zero
        with nothing for a run with no failing step's log."""
        got = self._gh(["run", "view", rid, "--repo", repo, "--log-failed"], timeout=180)
        if got.returncode != 0:
            said = _redact(got.stderr or "").strip().removeprefix("gh: ")[-160:]
            return "", f"could not be read ({said})" if said else "could not be read"
        return (got.stdout, "") if got.stdout else ("", "was empty")

    @staticmethod
    def _failing_runs(repo: str, rows: list[dict]) -> tuple[dict[str, list[str]], list[str]]:
        """Run id → the names of the failing blocking `code` rows of `pr_checks` that link to it,
        for the workflow runs of `repo` only (C-18), in the rows' order, the first `_RUNS_READ`;
        and the names of the rows whose run is past them.

        ONE SELECTION FOR THE LOG AND THE RE-RUN (#756): the CI repair decides from the log of
        these runs whether the change touched the failure, then re-runs their failed jobs. Two
        loops could come to pick different runs, and the re-run would retry a check whose log the
        decision never read. The bound is here for the same reason: when it was `[:2]` in
        `failed_ci_logs` alone, a third red run was re-run on the first two's logs (measured
        2026-10-20 with three red runs: logs of runs 1 and 2 read, runs 1-3 re-run). A run past
        the bound is neither read nor re-run: it stays red, and the next attempt takes it up.
        Its checks are answered beside the selection so that `rerun_failed` can name them: the
        pull request is told they were not re-run (re-review on c4f591b, 2026-10-20)."""
        runs: dict[str, list[str]] = {}
        for row in rows:
            if not (row["blocking"] and row["kind"] == "code"
                    and str(row.get("bucket") or "").lower() in ("fail", "cancel")):
                continue
            if row.get("declared"):
                continue  # its findings are a comment, not this run's log
            named = _ACTIONS_RUN.match(github_host.path_here(str(row.get("url") or "")))
            if named and named.group(1).lower() == repo.lower():
                runs.setdefault(named.group(2), []).append(str(row.get("name") or ""))
        ordered = list(runs.items())
        return (dict(ordered[:_RUNS_READ]),
                [name for _rid, names in ordered[_RUNS_READ:] for name in names])

    def rerun_failed(self, *, pr: str) -> Reran:
        """Re-run the failed jobs of the runs `failed_ci_logs` read a log from (#756): `gh run
        rerun <id> --failed --repo <the pull request's repository>`, once per run. Answers the
        names of the checks whose run was re-run, and in `left` the red checks whose run was past
        the `_RUNS_READ` whose logs were read, so neither read nor re-run; `[]` when no red
        required check is a run of this repository (a status, another app's check, a run on
        another host). A run left past the bound is not a refusal: refusing would launch the agent
        at once on the logs that named no changed file.

        A RUN WHOSE FAILING LOG DOES NOT READ IS NOT RE-RUN. `failed_ci_logs` skips a run whose
        `gh run view --log-failed` fails or comes back empty, so the decision to re-run instead of
        repairing never saw that run's failure; until the human round of 2026-10-20 it was re-run
        all the same (measured on 28e9226: run 2's read exits 1, and `gh run rerun 2 --failed` was
        asked). So each selected run's log is read again here, by `_failing_log`, before it is
        re-run: one more `gh run view --log-failed` per selected run (at most `_RUNS_READ`, so
        two), on the re-run paths only; `failed_ci_logs` makes no extra call. Read here rather
        than remembered from `failed_ci_logs`, because the two are called from different
        activities and nothing carries the adapter's state between them.

        RAISES `RerunRefused` when the checks could not be read, when a run's log did not read
        (naming the run and why), or when `gh` refused a run: an App without `Actions: write`
        (HTTP 403), a run still in progress. Every run is asked even after one refused, so the
        refusal names each run left out, and the checks that did re-run."""
        from beeverforge.adapters.forge.base import RerunRefused

        repo = self._repo_of_pr(pr)
        try:
            rows = self.pr_checks(pr=pr)
        except RuntimeError as exc:
            raise RerunRefused(f"the checks of this pull request could not be read "
                               f"({str(exc)[:160]})") from exc
        rerun: list[str] = []
        refusals: list[str] = []
        unread: list[str] = []
        selected, left = self._failing_runs(repo, rows)
        for rid, names in selected.items():
            _text, why_not = self._failing_log(repo, rid)
            if why_not:
                unread.append(f"run {rid}, whose failing log {why_not}")
                continue
            p = self._gh(["run", "rerun", rid, "--failed", "--repo", repo])
            if p.returncode == 0:
                rerun.extend(names)
            else:
                refusals.append(f"run {rid}: "
                                f"{_redact(p.stderr or '').strip().removeprefix('gh: ')[-200:]}")
        if refusals or unread:
            done = f"; re-ran {', '.join(rerun)}" if rerun else ""
            said = ([f"did not re-run {'; '.join(unread)}"] if unread else []) + (
                [f"gh run rerun refused {'; '.join(refusals)}"] if refusals else [])
            raise RerunRefused(f"{'; '.join(said)}{done}")
        return Reran(rerun, left=left)

    def rerun_check(self, *, pr: str, name: str) -> Reran:
        """Run a declared check again (#1206): the workflow the project declared for it,
        dispatched with the pull request's number — `gh workflow run <file> --repo <repo> -f
        <input>=<n>` — or, when none is declared, the workflow run that published its status,
        re-run whole (`_rerun_the_run_behind`).

        NOT `rerun_failed` (review of #1334): it re-runs the failed jobs of the pull request's own
        red builds, and `_failing_runs` skips a declared check by design, so it never re-ran the
        review. Its own docstring said so, and the fallback re-ran nothing.

        RAISES `RerunRefused` in the forge's words when `gh` refuses (an App without `Actions:
        write`, a workflow without `workflow_dispatch`, a run still in progress)."""
        from beeverforge.adapters.forge.base import RerunRefused

        declared = self.declared_checks.get(name)
        workflow = str(getattr(declared, "rerun_workflow", "") or "")
        if not workflow:
            return self._rerun_the_run_behind(pr, name)
        field = str(getattr(declared, "rerun_input", "") or "pr")
        number = pr.rstrip("/").rsplit("/", 1)[-1]
        if not number.isdigit():
            raise RerunRefused(f"{pr} names no pull request number to give '{workflow}'")
        got = self._gh(["workflow", "run", workflow, "--repo", self._repo_of_pr(pr),
                        "-f", f"{field}={number}"])
        if got.returncode != 0:
            said = _redact(got.stderr or "").strip().removeprefix("gh: ")[-200:]
            raise RerunRefused(f"gh workflow run {workflow} refused: {said or 'no reason given'}")
        return Reran([name])

    def _rerun_the_run_behind(self, pr: str, name: str) -> Reran:
        """Re-run the workflow run the status of `name` links to — `gh run rerun <id> --repo <the
        pull request's repository>` — WHOLE, not `--failed`: a review that ended "Inconclusive"
        is a run whose jobs passed and published a red status, so it has no failed job to re-run.

        `[]` WHEN NOTHING CAN RE-RUN IT: the status links to no workflow run of the pull request's
        repository (another repository's run, or wherever the app that posted it chose), or no row
        of that name is there. The caller says so, and the person is asked at once.

        A RE-RUN IS THE RUN AGAIN, NOT A PROMISE OF A VERDICT: a workflow that skips a head it
        already gave a status publishes nothing new, and the watch asks a person when its wait is
        over. Such a project declares `rerun_workflow`.

        RAISES `RerunRefused` when the checks could not be read, or `gh` refused the re-run."""
        from beeverforge.adapters.forge.base import RerunRefused

        repo = self._repo_of_pr(pr)
        try:
            rows = self.pr_checks(pr=pr)
        except RuntimeError as exc:
            raise RerunRefused(f"the checks of this pull request could not be read "
                               f"({str(exc)[:160]})") from exc
        link = next((str(r.get("url") or "") for r in rows if r.get("name") == name), "")
        named = _ACTIONS_RUN.match(github_host.path_here(link))
        if not named or named.group(1).lower() != repo.lower():
            return Reran()
        rid = named.group(2)
        got = self._gh(["run", "rerun", rid, "--repo", repo])
        if got.returncode != 0:
            said = _redact(got.stderr or "").strip().removeprefix("gh: ")[-200:]
            raise RerunRefused(f"gh run rerun {rid} refused: {said or 'no reason given'}")
        return Reran([name])

    def merge_commit_sha(self, *, pr: str) -> str | None:
        import json as _json

        p = self._gh(["pr", "view", pr, "--repo", self.repo, "--json", "mergeCommit"])
        if p.returncode != 0:
            raise self._failure(p, f"gh pr view failed: {_redact(p.stderr)}")
        try:
            mc = _json.loads(p.stdout or "{}").get("mergeCommit") or {}
        except ValueError as exc:
            raise RuntimeError("gh pr view returned malformed JSON") from exc
        return (mc.get("oid") or "").strip() or None

    def deploy_run_status(self, *, sha: str, workflow: str) -> tuple[str, str | None]:
        import json as _json

        # Find the deploy workflow's run ON THIS COMMIT — scoped by --workflow (the deploy's
        # file/name) and matched on headSha so a later unrelated run never fools the watch.
        p = self._gh([
            "run", "list", "--repo", self.repo, "--workflow", workflow, "--limit", "30",
            "--json", "databaseId,headSha,status,conclusion,url",
        ])
        if p.returncode != 0:
            raise self._failure(p, f"gh run list failed: {_redact(p.stderr)}")
        try:
            runs = _json.loads(p.stdout or "[]")
        except ValueError as exc:
            raise RuntimeError("gh run list returned malformed JSON") from exc
        run = next((r for r in runs if (r.get("headSha") or "") == sha), None)
        if not run:
            return "none", None
        url = run.get("url")
        # A run that hasn't reached "completed" is still deploying — pending, not judged.
        if (run.get("status") or "").lower() != "completed":
            return "pending", url
        return ("success" if (run.get("conclusion") or "").lower() == "success"
                else "failure"), url

    def dispatch_workflow(self, *, workflow: str, ref: str) -> None:
        """Trigger a `workflow_dispatch` GitHub Actions workflow (on-demand e2e, ADR-0008)."""
        p = self._gh(["workflow", "run", workflow, "--repo", self.repo, "--ref", ref])
        if p.returncode != 0:
            raise self._failure(p, f"gh workflow run {workflow} failed: {_redact(p.stderr)}")

    def deploy_runs(self, *, workflow: str, branch: str, limit: int = 20) -> list[dict] | None:
        """`DeployHistoryForge.deploy_runs`: the runs of `workflow` on `branch`, newest first."""
        import json as _json

        p = self._gh([
            "run", "list", "--repo", self.repo, "--workflow", workflow, "--branch", branch,
            "--limit", str(max(1, min(int(limit), 100))),
            "--json", "databaseId,headSha,status,conclusion,url,createdAt",
        ])
        if p.returncode != 0:
            raise self._failure(p, f"gh run list failed: {_redact(p.stderr)}")
        try:
            rows = _json.loads(p.stdout or "[]")
        except ValueError as exc:
            raise RuntimeError("gh run list returned malformed JSON") from exc
        out = []
        for r in rows:
            done = (r.get("status") or "").lower() == "completed"
            status = ("pending" if not done else
                      "success" if (r.get("conclusion") or "").lower() == "success" else "failure")
            out.append({"id": str(r.get("databaseId") or ""), "sha": r.get("headSha") or "",
                        "status": status, "url": r.get("url") or "",
                        "at": r.get("createdAt") or ""})
        return out

    def runs_on(self, *, branch: str, limit: int = 40) -> list[dict] | None:
        """`RunsAgainForge.runs_on`: the branch's runs, whatever the workflow, without the ones a
        timer started."""
        import json as _json

        p = self._gh([
            "run", "list", "--repo", self.repo, "--branch", branch,
            "--limit", str(max(1, min(int(limit), 100))), "--json",
            "databaseId,headSha,status,conclusion,url,createdAt,workflowName,event",
        ])
        if p.returncode != 0:
            raise self._failure(p, f"gh run list failed: {_redact(p.stderr)}")
        try:
            rows = _json.loads(p.stdout or "[]")
        except ValueError as exc:
            raise RuntimeError("gh run list returned malformed JSON") from exc
        return [{"id": str(r.get("databaseId") or ""), "sha": r.get("headSha") or "",
                 "status": ("pending" if (r.get("status") or "").lower() != "completed" else
                            _HOW_IT_ENDED.get((r.get("conclusion") or "").lower(), "failure")),
                 "url": r.get("url") or "", "at": r.get("createdAt") or "",
                 "name": r.get("workflowName") or ""}
                for r in rows if (r.get("event") or "").lower() != "schedule"]

    def run_again(self, *, run: str) -> None:
        """`RunsAgainForge.run_again`: `gh run rerun <id> --failed`."""
        p = self._gh(["run", "rerun", str(run), "--failed", "--repo", self.repo])
        if p.returncode != 0:
            raise self._failure(p, f"gh run rerun refused: {_redact(p.stderr)}")

    def contains(self, *, sha: str, commit: str) -> bool | None:
        """`DeployHistoryForge.contains`, by the compare API: `sha...commit` reads `ahead` or
        `identical` when `sha` is `commit` or one of its ancestors, `behind` or `diverged` when it
        is not."""
        p = self._gh(["api", f"repos/{self.repo}/compare/{sha}...{commit}", "--jq", ".status"])
        if p.returncode != 0:
            raise self._failure(p, f"gh api compare failed: {_redact(p.stderr)}")
        said = (p.stdout or "").strip().strip('"').lower()
        if said in ("ahead", "identical"):
            return True
        if said in ("behind", "diverged"):
            return False
        return None

    def deploy_failure(self, *, run: str) -> dict | None:
        """`DeployHistoryForge.deploy_failure`: the run's first failed job, its failed step, and
        the end of the failed steps' log (`gh run view --log-failed`)."""
        import json as _json

        p = self._gh(["run", "view", str(run), "--repo", self.repo, "--json", "jobs,url"])
        if p.returncode != 0:
            raise self._failure(p, f"gh run view failed: {_redact(p.stderr)}")
        try:
            seen = _json.loads(p.stdout or "{}")
        except ValueError as exc:
            raise RuntimeError("gh run view returned malformed JSON") from exc
        job = next((j for j in seen.get("jobs") or []
                    if (j.get("conclusion") or "").lower() == "failure"), None)
        if job is None:
            return None
        step = next((s.get("name") for s in job.get("steps") or []
                     if (s.get("conclusion") or "").lower() == "failure"), "")
        logged = self._gh(["run", "view", str(run), "--repo", self.repo, "--log-failed"])
        excerpt = ("\n".join((logged.stdout or "").splitlines()[-LOG_LINES_READ:])
                   if logged.returncode == 0 else "")
        return {"stage": stage_path(" / ".join(x for x in (job.get("name"), step) if x)),
                "url": job.get("url") or seen.get("url") or "", "excerpt": excerpt}

    def changed_files(self, *, pr: str) -> list[ChangedFile] | None:
        """`ChangedFilesForge.changed_files`, from the pull request's own list of files, every page
        of it. A rename is the file under its new name AND its old name as removed: a protected
        file moved away (a pipeline into `docs/`) is a change to it, and Azure DevOps lists both."""
        import json as _json

        number = re.search(r"(\d+)/?$", str(pr or "").split("?", 1)[0].strip())
        if number is None:
            return None
        got = self._gh(["api", f"repos/{self._repo_of_pr(pr)}/pulls/{number.group(1)}/files",
                        "--paginate", "--jq",
                        ".[] | [.status, .filename, .previous_filename] | @json"])
        if got.returncode != 0:
            log.warning("could not read the files of %s (%s)", pr,
                        _redact((got.stderr or "").strip())[:160])
            return None
        out: list[ChangedFile] = []
        for line in (got.stdout or "").splitlines():
            if not line.strip():
                continue
            status, path, *rest = _json.loads(line)
            out.append(ChangedFile(path=str(path), how={
                "added": ADDED, "copied": ADDED, "renamed": ADDED, "removed": REMOVED,
            }.get(str(status), CHANGED)))
            if rest and rest[0] and str(status) == "renamed":
                out.append(ChangedFile(path=str(rest[0]), how=REMOVED))
        return out

    def commits(self, *, pr: str) -> list[CommitHand] | None:
        """`base.commits_of` (#1303, F2): every commit on `pr`, oldest first, each as GitHub's own
        `pulls/<n>/commits` names it — the MATCHED account for its author and its committer (""
        when GitHub could not tie one to a verified email), beside the raw `commit.author`/
        `commit.committer` text anybody with push access sets by hand."""
        import json as _json

        number = re.search(r"(\d+)/?$", str(pr or "").split("?", 1)[0].strip())
        if number is None:
            return None
        got = self._gh(["api", f"repos/{self._repo_of_pr(pr)}/pulls/{number.group(1)}/commits",
                        "--paginate", "--jq",
                        ".[] | [.sha, (.author.login // \"\"), (.committer.login // \"\"), "
                        ".commit.author.name, .commit.author.email, .commit.committer.name, "
                        ".commit.committer.email] | @json"])
        if got.returncode != 0:
            log.warning("could not list the commits of %s (%s)", pr,
                        _redact((got.stderr or "").strip())[:160])
            return None
        out: list[CommitHand] = []
        for line in (got.stdout or "").splitlines():
            if not line.strip():
                continue
            sha, al, cl, an, ae, cn, ce = _json.loads(line)
            out.append(CommitHand(sha=str(sha), author_login=str(al), committer_login=str(cl),
                                  author_name=str(an), author_email=str(ae),
                                  committer_name=str(cn), committer_email=str(ce)))
        return out

    def file_link(self, *, path: str, commit: str, pr: str) -> str:
        """`ChangedFilesForge.file_link`: the file's page at the commit, in the repository the pull
        request's own URL names."""
        from urllib.parse import quote

        return (f"https://{self._host()}/{self._repo_of_pr(pr)}/blob/{quote(commit)}/"
                f"{quote(path.lstrip('/'))}")

    def run_artefacts(self, *, run: str) -> list[dict]:
        """`RunContentsForge.run_artefacts`: the run's artefacts, the first hundred — a run that
        holds more says so, with one that has no name."""
        import json as _json

        p = self._gh(["api", f"repos/{self.repo}/actions/runs/{run}/artifacts?per_page=100"])
        if p.returncode != 0:
            raise self._failure(p, f"gh api artifacts failed: {_redact(p.stderr)}")
        try:
            seen = _json.loads(p.stdout or "")
            rows = [a for a in seen["artifacts"] if isinstance(a, dict)]
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError("gh api artifacts answered something that is no listing") from exc
        out = [{"name": str(a.get("name") or ""), "id": str(a.get("id") or ""),
                "size": int(a.get("size_in_bytes") or 0), "expired": bool(a.get("expired"))}
               for a in rows if a.get("name")]
        return out if int(seen.get("total_count") or 0) <= len(rows) else [*out, {"name": ""}]

    def artefact_files(self, *, run: str, artefact: dict, timeout: float) -> list[str] | None:
        """`RunContentsForge.artefact_files`: the names in the artefact's zip, which is the only
        form GitHub serves it in — read in memory and never extracted. One larger than
        `ARTEFACT_BYTES`, or expired, is not opened."""
        import io
        import zipfile

        size = int(artefact.get("size") or 0)
        if not artefact.get("id") or artefact.get("expired") or size > ARTEFACT_BYTES:
            return None
        held = self._gh_bytes(
            ["api", f"repos/{self.repo}/actions/artifacts/{artefact['id']}/zip"], timeout)
        if held is None:
            return None
        try:
            with zipfile.ZipFile(io.BytesIO(held)) as z:
                return [i.filename for i in z.infolist() if not i.is_dir()]
        except zipfile.BadZipFile:
            log.info("the artefact %s of run %s is no zip that can be read", artefact.get("name"),
                     run)
            return None

    def test_run(self, *, run: str, timeout: float) -> dict | None:
        """`TestResultsForge.test_run`: the run, and the tests of the JUnit reports among its
        artefacts — GitHub keeps no results of its own, and a report is what every runner can
        leave. `name` is the workflow's file, the one `dispatch_workflow` takes."""
        import json as _json

        p = self._gh(["api", f"repos/{self.repo}/actions/runs/{run}"], timeout=timeout)
        if p.returncode != 0:
            raise self._failure(p, f"gh api run failed: {_redact(p.stderr)}")
        got = _json.loads(p.stdout or "")
        done = str(got.get("status") or "").lower() == "completed"
        return {"id": str(got.get("id") or run),
                "name": str(got.get("path") or "").split("@")[0].rsplit("/", 1)[-1]
                or str(got.get("name") or ""),
                "url": str(got.get("html_url") or ""), "sha": str(got.get("head_sha") or ""),
                "branch": str(got.get("head_branch") or ""), "at": str(got.get("updated_at") or ""),
                "status": ("pending" if not done else "success" if str(
                    got.get("conclusion") or "").lower() == "success" else "failure"),
                "tests": self._tests_of(str(run), timeout)}

    def _tests_of(self, run: str, timeout: float) -> list[dict] | None:
        """The tests of every JUnit report a run published — None when one could not be opened, or
        the listing is not whole: what it held is then not known, and it is not "none"."""
        import io
        import zipfile

        from beeverforge.util.junit import NotAReport, results

        try:
            rows = self.run_artefacts(run=run)
        except Exception as exc:  # noqa: BLE001 — unread, and never "it published none"
            log.warning("the artefacts of run %s could not be listed (%s)", run, str(exc)[:160])
            return None
        out: list[dict] = []
        until = time.monotonic() + timeout
        for row in rows:
            left = until - time.monotonic()
            held = (self._gh_bytes(["api", f"repos/{self.repo}/actions/artifacts/{row['id']}/zip"],
                                   left)
                    if left > 0 and row.get("id") and not row.get("expired")
                    and int(row.get("size") or 0) <= ARTEFACT_BYTES else None)
            if held is None:
                log.warning("the artefact %r of run %s could not be opened for its test results",
                            row.get("name"), run)
                return None
            try:
                with zipfile.ZipFile(io.BytesIO(held)) as z:
                    for item in z.infolist():
                        if item.filename.lower().endswith(".xml"):
                            out += results(z.read(item) if item.file_size <= ARTEFACT_BYTES
                                           else b"")
            except (zipfile.BadZipFile, NotAReport) as exc:
                log.warning("a report of run %s could not be read (%s)", run, str(exc)[:160])
                return None
        return out

    def _gh_bytes(self, args: list[str], timeout: float) -> bytes | None:
        """What `gh` answers as BYTES (`_gh` reads text) — None when it failed, said in the log."""
        env = self._env_or_refusal(args)
        if isinstance(env, subprocess.CompletedProcess):
            log.info("gh %s was not asked: %s", args[1], _redact(env.stderr or "")[:160])
            return None
        p = subprocess.run(["gh", *args], capture_output=True, timeout=timeout, env=env)
        github_spend.SPEND.note(env.get(github_host.token_variable()), args, p)
        if p.returncode != 0:
            log.info("gh %s failed: %s", args[1],
                     _redact(p.stderr.decode(errors="replace"))[:160])
            return None
        return p.stdout

    def latest_run(self, *, workflow: str) -> dict | None:
        """The most recent run of `workflow` as {id, status, conclusion, url, created_at} —
        for polling a just-dispatched run to completion. None if there are none."""
        import json as _json

        p = self._gh([
            "run", "list", "--repo", self.repo, "--workflow", workflow, "--limit", "1",
            "--json", "databaseId,status,conclusion,url,createdAt",
        ])
        if p.returncode != 0:
            raise self._failure(p, f"gh run list failed: {_redact(p.stderr)}")
        try:
            rows = _json.loads(p.stdout or "[]")
        except ValueError:
            return None
        if not rows:
            return None
        r = rows[0]
        return {"id": r.get("databaseId"), "status": r.get("status"),
                "conclusion": r.get("conclusion"), "url": r.get("url"),
                "created_at": r.get("createdAt")}

    def create_repository(self, *, name: str, private: bool = True,
                          description: str = "", template: str = "") -> tuple[str, bool]:
        """See `RepositoryCreatingForge`. `(owner/name, created)`.

        THE OWNER COMES FROM THE PROJECT'S OWN REPO, never from a parameter. A caller that could
        name the organisation could create a repository in one this deployment was never pointed
        at — and the credential is an installation with write access to a client's org, so that is
        not a hypothetical. `name` is the repository only; the org is where this project already
        lives.

        EXISTENCE IS CHECKED FIRST, and the check is what makes this idempotent: `gh repo create`
        fails with "Name already exists" and that failure is indistinguishable, by exit status,
        from a permission refusal. Asking first turns the expected case into a normal return and
        leaves the raise for the case that genuinely cannot proceed.
        """
        owner = (self.repo or "").split("/")[0].strip()
        if not owner:
            raise ValueError(
                "cannot create a repository: this project does not name an `owner/name` repo, so "
                "there is no organisation to create it in. Refusing to guess one — the credential "
                "here can write to a client's whole organisation.")
        bare = name.strip().strip("/").split("/")[-1]
        if not bare:
            raise ValueError(f"cannot create a repository called {name!r}")
        template = (template or "").strip().strip("/")
        if template.startswith("-") or (template and "/" not in template):
            raise ValueError(f"a template repository is named `owner/name`, not {template!r}")
        full = f"{owner}/{bare}"

        seen = self._gh_read(["repo", "view", full, "--json", "name"], f"look up {full}")
        if seen is not None and seen.returncode == 0:
            return full, False

        made = self._gh(["repo", "create", full,
                         "--private" if private else "--public",
                         *(["--description", description] if description else []),
                         *(["--template", template] if template else [])])
        if made.returncode != 0:
            err = (made.stderr or made.stdout or "").strip()
            if "not accessible by integration" not in err.lower():
                raise self._failure(made, f"could not create {full}: {_redact(err[:300])}")
            # `gh repo create` is a GraphQL mutation GitHub refuses to EVERY App installation
            # token, and the raw refusal reads like a platform bug when it is a credential
            # class (pilot, 2026-08-13). What exists instead depends on who the owner is, so
            # the owner is asked first — the probe-then-decide the board setup already earned
            # on a live personal account.
            kind = self._gh(["api", f"users/{owner}", "--jq", ".type"])
            self._raise_if_limited(kind)
            owner_type = (kind.stdout or "").strip() if kind.returncode == 0 else ""
            if owner_type == "Organization":
                if template:
                    rest = self._gh(["api", "--method", "POST",
                                     f"repos/{template}/generate",
                                     "-f", f"owner={owner}", "-f", f"name={bare}",
                                     "-F", f"private={'true' if private else 'false'}",
                                     *(["-f", f"description={description}"] if description
                                       else [])])
                else:
                    rest = self._gh(["api", "--method", "POST", f"orgs/{owner}/repos",
                                     "-f", f"name={bare}",
                                     "-F", f"private={'true' if private else 'false'}",
                                     *(["-f", f"description={description}"] if description
                                       else [])])
                if rest.returncode != 0:
                    self._raise_if_limited(rest)
                    raise RuntimeError(
                        f"the GitHub App cannot create {full}: its Repository → Administration "
                        f"permission is not Read and write. Grant it on the App's settings "
                        f"page, accept the permission update on the installation "
                        f"(docs/setup/github.md §1), and re-run — this step is idempotent. Or "
                        f"create the repository yourself and declare it: "
                        f"`beeverforge product declare <project> {full}`")
            else:
                raise RuntimeError(
                    f"a GitHub App token cannot create a repository on a personal account "
                    f"({owner} is a user, not an organisation) — no permission changes that. "
                    f"Two ways forward: keep the classic PAT the board already uses (scopes "
                    f"repo+project, docs/setup/github.md §6) in BEEVERFORGE_TRACKER_TOKEN and "
                    f"re-run — the factory creates the repository with it; or create {full} "
                    f"yourself and declare it: `beeverforge product declare <project> {full}`. "
                    f"Both are idempotent.")
        # RE-READ RATHER THAN TRUST THE EXIT STATUS, the same rule `delete_branch` documents one
        # screen up: `gh` has answered 0 for requests that changed nothing. A creation reported as
        # done over a repository that does not exist would have the product role fail to write a
        # requirement an hour later, in a message about something else entirely.
        again = self._gh_read(["repo", "view", full, "--json", "name"], f"confirm {full}")
        if again is None or again.returncode != 0:
            raise RuntimeError(
                f"{full} was reported created and cannot be read back — treating it as not "
                f"created, because a repository nobody can reach is worse than one nobody made")
        return full, True

    #: `state` values GitHub uses for a workflow that will not run. `active` is the only live one;
    #: everything else here means the file is on disk and the forge is ignoring it.
    #:
    #: LISTED RATHER THAN INVERTED (`!= "active"`) on purpose: a state GitHub adds later would
    #: otherwise be silently treated as disabled, and demoting a LIVE gate into a question is the
    #: error that costs a client their real CI. An unknown state stays live and is logged.
    _DEAD_STATES = frozenset({"disabled_manually", "disabled_inactivity", "disabled_fork"})

    def disabled_ci_paths(self, repo: str = "") -> list[str] | None:
        """Workflow files GitHub reports as switched off. `None` when the API would not answer.

        The state is a property of the FORGE, not of the file — which is the whole reason this
        exists: `.github/workflows/ci.yml` reads identically whether it runs on every push or has
        not run since somebody disabled it in the Actions tab (pilot, 2026-08-14)."""
        target = repo or self.repo
        p = self._gh_read(
            ["api", f"repos/{target}/actions/workflows?per_page=100",
             "--jq", ".workflows[] | .state + \"\\t\" + .path"],
            f"list the workflows of {target}")
        if p is None or p.returncode != 0:
            # NOT `[]`. A repository whose workflows we could not list is not a repository with no
            # disabled ones, and the caller renders those two differently by design.
            if p is not None:
                log.info("could not read the workflow states of %s (%s) — the onboarding will "
                         "not know which pipelines are switched off", target,
                         _redact(p.stderr)[:160])
            return None
        out: list[str] = []
        for line in p.stdout.splitlines():
            state, _tab, path = line.partition("\t")
            state, path = state.strip(), path.strip().lstrip("/")
            if not path:
                continue
            if state in self._DEAD_STATES:
                out.append(path)
            elif state != "active":
                log.info("%s reports workflow %s in state %r, which this adapter does not know — "
                         "treating it as live, because demoting a working gate is the more "
                         "expensive mistake", target, path, state)
        return sorted(set(out))

    # ---- a card's claim, for deployments that share one board (#749) ------------------------

    def claim(self, card: str, holder: Holder, *, repo: str = "") -> Claimed | HeldBy:
        """Create `refs/beeverforge/claims/<card key>` in `repo`, pointing at an annotated tag
        object whose message names `holder` — if no such ref exists. See `base.ClaimingForge`.

        THE REF'S CREATE IS THE CLAIM. `POST git/refs` refuses a ref that exists with `422
        Reference already exists`, and only one of two callers can create it. GitHub's contract
        for that route takes any fully qualified ref that starts with `refs` and has at least two
        slashes, so the claim lives outside `refs/heads` and `refs/tags`: no branch, and no tag a
        release, `latest_tag` or a tag-triggered workflow would read.

        REST ONLY — `commits/HEAD`, `git/tags` and `git/refs` — so a claim spends none of the
        installation's GraphQL points, which the board already spends (#728).

        Any refusal other than "already exists" raises `ClaimFailed`: a 403 or a 404 is not a
        claim, and reading it as one would let two deployments work one card.

        A 5XX IS GITHUB NOT ANSWERING, not a refusal: the ref's create may have gone through before
        the answer was lost, so the claim is READ BACK, as the Azure row reads it — a claim there
        names who holds it, this deployment included; none there raises `ClaimUnanswered`, which
        the engine asks again rather than failing the job."""
        target = self._repo_or_self(repo)
        head = self._gh(["api", f"repos/{target}/commits/HEAD", "--jq", ".sha"])
        self._raise_if_limited(head)
        sha = (head.stdout or "").strip()
        if head.returncode != 0 or not sha:
            self._raise_if_unanswered(head, card, target)
            raise ClaimFailed(f"GitHub did not answer the head of {target}, which the claim of "
                              f"{card} points at ({redact(head.stderr)[-200:]}) — check the "
                              f"forge credential can read {target}")
        tag = self._gh(["api", "--method", "POST", f"repos/{target}/git/tags",
                        "-f", f"tag=beeverforge-claim-{claim_key(card)}",
                        "-f", f"message={holder.message()}", "-f", f"object={sha}",
                        "-f", "type=commit", "--jq", ".sha"])
        self._raise_if_limited(tag)
        tag_sha = (tag.stdout or "").strip()
        if tag.returncode != 0 or not tag_sha:
            self._raise_if_unanswered(tag, card, target)
            raise ClaimFailed(f"GitHub did not create the claim of {card} in {target} "
                              f"({redact(tag.stderr)[-200:]}) — the forge credential needs "
                              f"contents: write on {target}")
        made = self._gh(["api", "--method", "POST", f"repos/{target}/git/refs",
                         "-f", f"ref={claim_ref(card)}", "-f", f"sha={tag_sha}"])
        if made.returncode == 0:
            return Claimed(holder=holder)
        self._raise_if_limited(made)
        if "Reference already exists" in f"{made.stderr or ''}\n{made.stdout or ''}":
            return settled(self.claim_holder(card, repo=repo), holder)
        if _A_5XX.search(made.stderr or ""):
            existing = self.claim_holder(card, repo=repo)
            if existing is not None:
                return settled(existing, holder)
            self._raise_if_unanswered(made, card, target)
        raise ClaimFailed(f"GitHub refused the claim of {card} in {target} "
                          f"({redact(made.stderr)[-200:]}) — the card is not worked until it can "
                          f"be claimed")

    @staticmethod
    def _raise_if_unanswered(p, card: str, target: str) -> None:
        """Raise `ClaimUnanswered` when `p` is GitHub answering a 5xx — not answering, which is
        asked again — and return for any other failure, which the caller refuses."""
        if _A_5XX.search(p.stderr or ""):
            raise ClaimUnanswered(f"GitHub did not answer the claim of {card} in {target} "
                                  f"({redact(p.stderr)[-200:]}) — it is asked again")

    def claim_holder(self, card: str, *, repo: str = "") -> Holder | None:
        """Who holds `card`'s claim in `repo`, None when the ref is not there (404). Raises when
        it could not be read, or names no holder — `ClaimUnanswered` for a 5xx, which is asked
        again. REST only, like `claim`."""
        read = self._claim_read(card, repo=repo)
        return None if read is None else read[0]

    def _claim_read(self, card: str, *, repo: str = "") -> tuple[Holder, str] | None:
        """`claim_holder`, with the tag object the claim ref pointed at when it was read — the
        object a release names as `beforeOid`, so it deletes only the claim it read."""
        import json as _json

        target = self._repo_or_self(repo)
        p = self._gh_read(["api", f"repos/{target}/git/ref/"
                                  f"{claim_ref(card).removeprefix('refs/')}"],
                          f"read the claim of {card} in {target}")
        if p is None:
            raise ClaimFailed(f"gh could not be run to read the claim of {card} in {target}")
        if p.returncode != 0:
            if "HTTP 404" in (p.stderr or ""):
                return None
            self._raise_if_unanswered(p, card, target)
            raise ClaimFailed(f"GitHub did not answer the claim of {card} in {target} "
                              f"({redact(p.stderr)[-200:]})")
        try:
            obj = (_json.loads(p.stdout or "{}") or {}).get("object") or {}
        except (ValueError, AttributeError):
            obj = {}
        if obj.get("type") != "tag" or not obj.get("sha"):
            raise ClaimFailed(f"the claim of {card} in {target} is not an annotated tag, so it "
                              f"names no deployment — remove {claim_ref(card)} by hand once no "
                              f"deployment works the card")
        return self._claim_tag_holder(card, target, str(obj["sha"])), str(obj["sha"])

    def _claim_tag_holder(self, card: str, target: str, tag_sha: str) -> Holder:
        """The holder named by the claim's tag object `tag_sha`: one REST read. Raises
        `ClaimFailed` (`ClaimUnanswered` for a 5xx) when it could not be read or names no one."""
        t = self._gh_read(["api", f"repos/{target}/git/tags/{tag_sha}", "--jq", ".message"],
                          f"read the claim of {card} in {target}")
        if t is None or t.returncode != 0:
            if t is not None:
                self._raise_if_unanswered(t, card, target)
            raise ClaimFailed(f"GitHub did not answer the claim of {card} in {target}"
                              + (f" ({redact(t.stderr)[-200:]})" if t is not None else ""))
        found = Holder.read(t.stdout or "")
        if found is None:
            raise ClaimFailed(f"the claim of {card} in {target} names no deployment — remove "
                              f"{claim_ref(card)} by hand once no deployment works the card")
        return found

    def _release_tag(self, target: str, ref: str, before: str) -> subprocess.CompletedProcess[str]:
        """GitHub rejects a tag as updateRefs.beforeOid (#1673). Git can lease the tag itself.

        Use an empty repository so neither the checkout's configuration nor its hooks participate.
        The expected object is the tag, never its commit: two holders may tag the same commit.
        """
        from beeverforge import gitcredential, gitowner, gitpin

        try:
            token = self.token or discover_token()
            if not token:
                return refused(["git", "push"], "no GitHub login available for the claim release")
            with tempfile.TemporaryDirectory() as scratch:
                env = gitowner._environment(scratch)
                init = subprocess.run(gitpin.argv(["init", "--bare", "--template="]), cwd=scratch,
                                      env=env, capture_output=True, text=True, timeout=15)
                if init.returncode:
                    return init
                # Keep the worker's network route and trust roots, never arbitrary Git options.
                for key in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
                    for name in (key, key.upper()):
                        if name in os.environ:
                            env[name] = os.environ[name]
                for source, option in (("SSL_CERT_FILE", "GIT_SSL_CAINFO"),
                                       ("SSL_CERT_DIR", "GIT_SSL_CAPATH")):
                    value = os.environ.get(option) or os.environ.get(source)
                    if value:
                        env[option] = value
                url = self.clone_url(target, token=token)
                command, signed_env = gitcredential.signed(gitpin.argv([
                    "push", f"--force-with-lease={ref}:{before}", "--", url, f":{ref}",
                ]), env)
                return subprocess.run(command, cwd=scratch, env=signed_env, capture_output=True,
                                      text=True, timeout=120)
        except (LoginRefused, OSError, subprocess.SubprocessError) as exc:
            return refused(["git", "push"], redact(str(exc)))

    def unclaim(self, card: str, holder: Holder, *, repo: str = "") -> bool:
        """Delete the card's claim ref in `repo` if it still names `holder` (#750). See
        `base.ReleasingForge`.

        A COMPARE-AND-DELETE, as the Azure DevOps row's: the claim is read — its holder and the
        tag object its ref points at — and deleted with GraphQL `updateRefs`, `beforeOid` that
        object and `afterOid` zeroes, which GitHub applies only while the ref still points there.
        REST has no such delete: a read then a `DELETE git/refs/…` deleted whatever was there, so
        a claim another deployment took between the two — its holder released it, the other
        claimed the card — was deleted, and an operator's audit named the wrong previous holder.
        The one GraphQL call of a claim's life: a release per job, never per poll (#728).

        If GitHub rejects the tag object type, Git tries the same conditional deletion with
        the original lease. On refusal, read again: a missing ref is released (the job and
        its worker's boot may race for it); the ref at another object is a claim taken meanwhile,
        left as it is (`False`); the ref still at the object read is GitHub refusing the delete,
        which raises naming the cause."""
        target = self._repo_or_self(repo)
        read = self._claim_read(card, repo=repo)
        if read is None:
            return True
        current, read_at = read
        if current != holder:
            return False
        node = self._gh(["api", f"repos/{target}", "--jq", ".node_id"])
        self._raise_if_limited(node)
        repo_id = (node.stdout or "").strip()
        if node.returncode != 0 or not repo_id:
            raise ClaimFailed(f"GitHub did not answer the id of {target}, which the release of the "
                              f"claim of {card} names ({redact(node.stderr)[-200:]}) — the claim "
                              f"stays until it is released")
        p = self._gh(["api", "graphql", "-f", f"query={_RELEASE_A_CLAIM}", "-f", f"repo={repo_id}",
                      "-f", f"name={claim_ref(card)}", "-f", f"before={read_at}"])
        if p.returncode == 0 and '"errors"' not in (p.stdout or ""):
            return True
        self._raise_if_limited(p)
        if "Invalid object type tag, expected commit" in (p.stderr or "") + (p.stdout or ""):
            p = self._release_tag(target, claim_ref(card), read_at)
            if p.returncode == 0:
                return True
        after = self._claim_read(card, repo=repo)
        if after is None:
            return True
        if after[1] != read_at:
            return False
        detail = redact(p.stderr or p.stdout or "")
        hint = ("check the token has contents: write — "
                if "Resource not accessible by integration" in detail else "")
        raise ClaimFailed(f"GitHub refused to release the claim of {card} in {target} "
                          f"({detail[-200:]}) — {hint}the claim stays until "
                          f"it is released")

    def claims_held(self, *, repo: str = "") -> list[tuple[str, Holder]]:
        """Every claim ref in `repo` and the holder each names, `(claim key, holder)` (#750): one
        `git/matching-refs` read and one tag read per claim, REST only. RAISES when the listing or
        a claim could not be read: an unread listing is not an empty one."""
        import json as _json

        target = self._repo_or_self(repo)
        prefix = CLAIM_REFS.removeprefix("refs/")
        p = self._gh_read(["api", f"repos/{target}/git/matching-refs/{prefix}"],
                          f"list the claims in {target}")
        if p is None or p.returncode != 0:
            raise ClaimFailed(f"GitHub did not list the claims in {target}"
                              + (f" ({redact(p.stderr)[-200:]})" if p is not None else ""))
        try:
            rows = _json.loads(p.stdout or "[]")
        except ValueError as exc:
            raise ClaimFailed(f"GitHub answered the claims in {target} with no list") from exc
        wanted: list[tuple[str, str]] = []  # (claim key, the claim's tag object)
        for row in rows if isinstance(rows, list) else []:
            name = str((row or {}).get("ref") or "")
            if not name.startswith(CLAIM_REFS):
                continue
            key = name.removeprefix(CLAIM_REFS)
            obj = (row or {}).get("object") or {}
            if obj.get("type") != "tag" or not obj.get("sha"):
                raise ClaimFailed(f"the claim of {card_of_key(key)} in {target} is not an "
                                  f"annotated tag, so it names no deployment — remove "
                                  f"{name} by hand once no deployment works the card")
            wanted.append((key, str(obj["sha"])))
        if not wanted:
            return []
        # The listing already gave each tag object: one read per claim, together, up to a bound.
        # `map` yields in the listing's order and re-raises the first unreadable claim. Each read
        # runs in a copy of this run's context, which holds its token: without it a thread signs in
        # for itself. One copy each, because a context is entered by one thread at a time.
        runs = [contextvars.copy_context() for _ in wanted]
        with ThreadPoolExecutor(max_workers=min(CLAIM_READS_AT_ONCE, len(wanted))) as pool:
            holders = list(pool.map(
                lambda ctx, w: ctx.run(self._claim_tag_holder, card_of_key(w[0]), target, w[1]),
                runs, wanted))
        return [(key, holder) for (key, _sha), holder in zip(wanted, holders, strict=True)]

    def latest_tag(self) -> str | None:
        p = self._gh(["api", f"repos/{self.repo}/tags?per_page=1", "--jq", ".[0].name"])
        # A spent limit is not "no tag yet" (#698): raise it so the caller waits for the reset.
        self._raise_if_limited(p)
        name = p.stdout.strip()
        return name or None

    def tags_at(self, *, sha: str) -> list[str]:
        """The tags of the commit `sha` (`base.tags_at`), of the repository's first hundred."""
        import json as _json

        p = self._gh(["api", f"repos/{self.repo}/tags?per_page=100"])
        if p.returncode != 0:
            raise self._failure(p, f"the tags could not be listed: {_redact(p.stderr)}")
        return [str(t.get("name") or "") for t in _json.loads(p.stdout or "[]")
                if ((t.get("commit") or {}).get("sha") or "") == sha]

    def create_tag(self, *, tag: str, ref: str) -> None:
        # Idempotent (D-16): if the tag already exists, a retry is a no-op — never a
        # duplicate ref or an error. Otherwise resolve `ref` to a sha and create it.
        if self._tag_exists(tag):
            return
        sha = self._ref_sha(ref)
        p = self._gh(
            ["api", "--method", "POST", f"repos/{self.repo}/git/refs",
             "-f", f"ref=refs/tags/{tag}", "-f", f"sha={sha}"]
        )
        if p.returncode != 0:
            if self._tag_exists(tag):  # created concurrently between our check and POST
                return
            raise self._failure(p, f"create tag {tag} failed: {_redact(p.stderr)}")

    def _tag_exists(self, tag: str) -> bool:
        return self._gh(["api", f"repos/{self.repo}/git/ref/tags/{tag}"]).returncode == 0

    def _ref_sha(self, ref: str) -> str:
        p = self._gh(["api", f"repos/{self.repo}/commits/{ref}", "--jq", ".sha"])
        sha = p.stdout.strip()
        if not sha:
            raise self._failure(p, f"could not resolve sha for {ref!r}: {_redact(p.stderr)}")
        return sha
