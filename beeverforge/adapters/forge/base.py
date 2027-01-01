"""ForgeAdapter — where code lives: branches, PRs, reviews, merges (GitHub, GitLab...).

Independent axis from the tracker. This is also where the platform *triggers*
lifecycle transitions (merge) — it triggers; the project's pipeline executes the
deploy with its own secrets (ADR-0001 D-12). Merge rights are governed by the floor
+ the bot credential, not by prompts.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator

from beeverforge.adapters.abilities import FORGE
from beeverforge.contracts.checks import OLDER_HEAD
from beeverforge.contracts.forge_capabilities import asked, can, cannot

log = logging.getLogger("beeverforge.forge")

ReviewEvent = Literal["approve", "comment", "request-changes"]

#: The note a description cut to its forge's limit ends with. Exported so the writer of the
#: description (`orchestrator/description.py`) strips what an earlier cut left before it fits again.
DESCRIPTION_CUT_NOTE = "[cut to fit this forge's description limit]"


#: The words `truncated` opens its marker with. Exported so a reader of a diff asks for the VALUE
#: this module writes rather than matching its prose: `repairable.changed_paths` reads a diff that
#: carries it as "could not see all of it", never as the whole change.
DIFF_CUT_MARKER = "[... this diff was cut here:"


def truncated(text: str, max_chars: int) -> str:
    """The tail of a diff that fits, and a MARKER when it did not.

    A diff that stops mid-hunk with nothing saying so reads as a change that ends there — a reader
    concludes the pull request does less than it does. The HEAD is kept rather than the tail, which
    is the opposite of a log: the first hunks of a diff are the change, and the tail is usually
    lockfiles and generated files.
    """
    if len(text) <= max_chars:
        return text
    return (text[:max_chars]
            + f"\n\n{DIFF_CUT_MARKER} {len(text)} characters in total, "
              f"{max_chars} shown. It is NOT the whole change.]\n")


#: The words `truncated_tail` opens its marker with, the log's counterpart of `DIFF_CUT_MARKER`:
#: `repairable.log_names_the_change` reads a log that carries it as "could not see all of it",
#: never as a log that names no changed file (#161).
LOG_CUT_MARKER = "[... this log was cut here:"


def log_cut_from(text: str) -> int:
    """How long the log was that `text` is a cut of (`LOG_CUT_MARKER`); 0 for a whole one."""
    found = re.search(re.escape(LOG_CUT_MARKER) + r" (\d+) characters in total", text or "")
    return int(found.group(1)) if found else 0


def truncated_tail(text: str, max_chars: int) -> str:
    """The tail of a failing log that fits, and a MARKER at its head when it did not (#161).

    A log cut with nothing saying so reads exactly like a whole one: a reader concludes that what
    is not in it was not there, when it was only not seen. The TAIL is kept, the opposite of a
    diff: a log's failure is at its end. The marker stands at the head because that is where the
    cut is. Redact before cutting, so a cut never splits a secret past the redactor.
    """
    if len(text) > max_chars:
        kept = text[len(text) - max_chars:]
        return (f"{LOG_CUT_MARKER} {len(text)} characters in total, the last {max_chars} "
                f"shown. It is NOT the whole log.]\n\n" + kept)
    return text


#: Lines kept before each `##[error]` line (#743): enough for the step's command and its output.
CONTEXT_BEFORE = 40
#: The token GitHub Actions and Azure Pipelines both write before a step's error. It is matched
#: anywhere in a line: gh prefixes each line with `<job>\t<step>\t<timestamp> `, Azure with a
#: timestamp, so a match at the start of a line never fires.
ERROR_TOKEN = "##[error]"
_EXCERPT_GAP = "[...]"
_EXCERPT_TAIL = "[... the end of the log:]"


def _excerpt_header(total: int, left_out: int, *, end: bool = True) -> str:
    """The marker line an error-anchored excerpt opens with. It names no file, so the relatedness
    rule reads only `LOG_CUT_MARKER` in it. It says "then its end" only when the end is shown:
    the errors and their context can take the whole budget (the review of #849)."""
    dropped = f"; {left_out} {ERROR_TOKEN} lines were left out" if left_out else ""
    then = ", then its end" if end else ""
    return (f"{LOG_CUT_MARKER} {total} characters in total; shown are its {ERROR_TOKEN} lines "
            f"with up to {CONTEXT_BEFORE} lines before each{then}{dropped}. "
            f"It is NOT the whole log.]")


class _Excerpt:
    """The lines an error-anchored excerpt keeps, with what they cost against `max_chars`.

    The cost of the body is the sum of `len(line) + 1` over its lines, gap lines included, which
    is exactly what `header + "\\n" + "\\n".join(body)` adds to the header. The header is reserved
    at its longest, so the excerpt never outgrows `max_chars` once the real count is written."""

    def __init__(self, lines: list[str], max_chars: int, errors: list[int]) -> None:
        self.lines = lines
        self.max_chars = max_chars
        self.reserve = len(_excerpt_header(len("\n".join(lines)), len(errors)))
        self.kept: dict[int, str] = {}
        self.cost = 0
        self.errors: list[int] = []

    def add(self, i: int, line: str | None = None) -> bool:
        line = self.lines[i] if line is None else line
        windows = 1 - ((i - 1) in self.kept) - ((i + 1) in self.kept) if self.kept else 0
        delta = len(line) + 1 + windows * (len(_EXCERPT_GAP) + 1)
        if self.reserve + self.cost + delta > self.max_chars:
            return False
        self.kept[i] = line
        self.cost += delta
        return True

    def keep_errors(self, errors: list[int]) -> None:
        """From the first error on: the first is usually the cause. One over the budget alone is
        cut to fit."""
        for e in errors:
            if not self.add(e):
                break
        if not self.kept:
            self.add(errors[0], self.lines[errors[0]][:max(self.max_chars - self.reserve - 1, 0)])
        self.errors = [e for e in errors if e in self.kept]

    def keep_headings(self, heading: Callable[[str], bool]) -> None:
        for e in self.errors:
            h = next((i for i in range(e - 1, -1, -1) if heading(self.lines[i])), None)
            if h is not None and h not in self.kept:
                self.add(h)

    def keep_context(self) -> None:
        """Nearest lines first, round the errors, so the budget drops the farthest first. A line
        that does not fit ends the context after its own distance, so one long line near one
        error does not cost the other errors their lines at that distance."""
        for d in range(1, CONTEXT_BEFORE + 1):
            ring = [e - d for e in self.errors if e - d >= 0 and e - d not in self.kept]
            fitted = [self.add(i) for i in ring]  # every line of the ring is tried
            if not all(fitted):
                return

    def render(self, total: int, left_out: int) -> str:
        body: list[str] = []
        last = -1
        for i in sorted(self.kept):
            if body and i != last + 1:
                body.append(_EXCERPT_GAP)
            body.append(self.kept[i])
            last = i
        out = _excerpt_header(total, left_out) + "\n" + "\n".join(body)
        rest = "\n".join(self.lines[last + 1:])
        room = self.max_chars - len(out) - len(_EXCERPT_TAIL) - 2
        if rest and room > 0:
            return out + "\n" + _EXCERPT_TAIL + "\n" + rest[-room:]
        return _excerpt_header(total, left_out, end=False) + "\n" + "\n".join(body)


def error_anchored_excerpt(text: str, max_chars: int, *,
                           heading: Callable[[str], bool] | None = None) -> str:
    """A failing log cut around its `##[error]` lines, then its end, within `max_chars` (#743).

    `truncated_tail` alone kept the last 6,000 characters. A job that failed on its first step
    wrote a ~251,000-character log whose last 6,000 were all post-job cleanup, so the repair never
    saw its `##[error]` line and both of its passes changed nothing. So every `##[error]` line is
    kept with up to `CONTEXT_BEFORE` lines before it, overlapping windows merged, and the rest of
    the budget is the log's end, never repeating a line a window shows. Under a tight budget the
    end goes first, then the farthest context, then the error lines from the last back (the
    maintainer's scope on #743): the error lines are kept first, their headings and nearest
    context next, and the end is given only what is left; the header says how many error lines
    were left out, and names the end only when it is shown. `heading` names a step's opening
    line (Azure's `### <record>`), kept for each error whose window does not reach it.

    The WHOLE string, markers included, is at most `max_chars` whenever `max_chars` holds the
    header (about 150 characters; the callers pass 6,000). Below that it is the header and a
    newline, as `truncated_tail`'s marker also comes on top of a tiny `max_chars`. A log with no
    `##[error]` line, or one that fits, is exactly `truncated_tail`. The header opens with
    `LOG_CUT_MARKER`, so the relatedness rule still reads the excerpt as cut. Pass text already
    redacted."""
    lines = text.split("\n")
    errors = [i for i, line in enumerate(lines) if ERROR_TOKEN in line]
    if not errors or len(text) <= max_chars:
        return truncated_tail(text, max_chars)
    excerpt = _Excerpt(lines, max_chars, errors)
    excerpt.keep_errors(errors)
    if heading is not None:
        excerpt.keep_headings(heading)
    excerpt.keep_context()
    left_out = len(errors) - len(excerpt.errors)
    out = excerpt.render(len(text), left_out)
    log.info("the failing log handed to repair is an error-anchored excerpt: %d %s line(s) found, "
             "%d kept, %d characters in total, %d shown",
             len(errors), ERROR_TOKEN, len(excerpt.errors), len(text), len(out))
    return out


def host_of(url: str) -> str:
    """The host an https URL names, lowercased, or `""` for anything else.

    `""` FOR SSH AND FOR SCP-STYLE REMOTES ON PURPOSE — `git@host:owner/name` has no scheme and
    every caller of this is deciding whether to inject a credential, which those two shapes do not
    take. One home rather than a `split("://")` at each adapter, because two of those had already
    been written by hand and the second one forgot that a URL may carry a port."""
    import urllib.parse

    if not url.lower().startswith("https://"):
        return ""
    return (urllib.parse.urlsplit(url).hostname or "").lower()


def carries_credentials(url: str) -> bool:
    """Whether `url` already has userinfo — a deployment's own credential helper or deploy key.

    Rewriting one of those is how a working setup starts failing after an upgrade, so every
    adapter leaves such a URL alone."""
    import urllib.parse

    return bool(urllib.parse.urlsplit(url).username or urllib.parse.urlsplit(url).password)


def address_of(url: str) -> str:
    """The repository a clone URL names, as `host/path` — safe to say outside the deployment.

    No scheme, user, token, query or fragment. A local path is its own address. NEVER RAISES, and
    answers `""` wherever a credential cannot be told from the rest: an unescaped `/`, `?` or `#`
    in a password, an address with an `@` that is neither a URL nor plainly `name@host:path` (a
    password typed without its scheme), one that cannot be parsed. Saying nothing is better than
    saying half of a token."""
    import re
    import urllib.parse

    text = (url or "").strip()
    if "://" in text:
        try:
            parts = urllib.parse.urlsplit(text)
        except ValueError:
            return ""
        if "@" in parts.path + parts.query + parts.fragment:
            return ""
        text = parts.netloc.rpartition("@")[2].lower() + parts.path
    elif "@" in text:
        # `name@host:path`, the other way of writing a remote, and nothing looser than that
        scp = re.fullmatch(r"[^/@:]+@([^/@:]+):/*([^@]*)", text)
        if not scp:
            return ""
        text = f"{scp[1].lower()}/{scp[2]}"
    else:
        return text
    return text.rstrip("/").removesuffix(".git")


@runtime_checkable
class ForgeAdapter(Protocol):
    def push_remote(self) -> str | None:
        """An authenticated HTTPS remote URL carrying the bot token, so the push is
        attributed to the bot. Per-provider scheme (GitHub: x-access-token, GitLab:
        oauth2). None → use the repo's ambient origin (dev)."""
        ...

    def clone_url(self, repo: str, *, token: str | None) -> str:
        """An HTTPS URL that clones `repo` on THIS forge, carrying `token` when there is one.

        A SIBLING OF `push_remote`, NOT A DUPLICATE. That one answers for the repository this
        adapter was built for and is what the job pushes to; this one answers for ANY repository
        the same forge hosts, because the callers that need it are cloning something else: the
        preflight sizes the CARD's repo (C-18 — one board, N repos), the knowledge pipeline reads
        the merged one, and the product module clones a docs repository that is not the code.

        IT EXISTS BECAUSE THE PLATFORM HAD A `clone_url()` THAT SAID `github.com` WITH NO BRANCH —
        in `runtime/fargate/entrypoint.py` — since moved to `runtime/boxed_job.py` for the same
        reason (ADR-0040) — reached from twenty call sites including the box clone, the preflight
        and the knowledge refresh. On an Azure project the box cloned
        `github.com/<repo>.git` (a 404, or worse somebody else's repository of that name) and the
        other two degraded silently: a ticket that proceeds UNSIZED, and a knowledge bundle that
        answers `no-repo` for ever with nobody told.

        A clone URL is provider knowledge — the host, the credential's shape, and for Azure DevOps
        an extra `/{project}/_git/` segment GitHub has no equivalent of. It belongs to the adapter
        that already holds all three."""
        ...

    def authenticated_url(self, url: str) -> str:
        """`url` carrying THIS ADAPTER'S credential, if it owns the host — otherwise untouched.

        THE QUESTION IS "IS THIS MY HOST", and only the adapter can answer it (#162). The neutral
        path had a helper that injected `x-access-token:<token>@` into ANY `https://` URL, which
        made it a credential-forwarding primitive: a project registered as GitHub whose
        `repo_path` names some other host got this deployment's App token sent there. That is not
        hypothetical — `project init` registers `kind="github"` for every URL that is not an Azure
        one, so a GitLab path arrives here labelled GitHub.

        A SIBLING OF `clone_url`, ASKING THE OTHER DIRECTION. That one is handed a repository and
        composes the whole URL; this one is handed a URL somebody else composed — a registry row,
        a manifest, an operator's paste — and only decides whether this adapter's credential
        belongs on it. Both need the same two facts (the host, and how this vendor spells a
        credential), which is why they live together.

        THE ADAPTER'S OWN CREDENTIAL, NEVER THE CALLER'S — the same rule `clone_url_for` states
        and for the same measured reason: every call site in this codebase hands the forge axis a
        GitHub credential, so a method that authenticated with whatever it was passed would wrap a
        `ghs_…` secret in Azure's spelling and send it to dev.azure.com. Taking no token at all is
        what makes that impossible rather than merely discouraged.

        UNTOUCHED IS THE HONEST ANSWER for a foreign host, an ssh remote, or a URL that already
        carries credentials of its own: the clone then fails saying it needs authentication, which
        is a sentence somebody can act on, rather than failing with another system's secret in the
        request — a 401 that reads like a revoked credential, the most expensive shape a
        configuration error takes."""
        ...

    # ---- acting on an ARBITRARY repository --------------------------------------------------
    #
    # THIS PORT WAS DESIGNED FROM WHAT A JOB WRITES, AND WENT BLIND WHERE IT READS. Everything
    # bound to `self.repo` answers about the repository the adapter was built for, because that is
    # where the job's branch, PR and CI live. The methods carrying `repo` take one for the same
    # reason `clone_url` does: their caller is asking about a DIFFERENT one — the product module
    # proposes a requirement in the documentation repository, which is not the code.
    #
    # That gap had a cost. `beeverforge/product/authoring.py` never went through this port at all;
    # it
    # shelled out to `gh` about `docs_repo` ~13 times. So when a deployment moved off GitHub the
    # capability did not port — it VANISHED, and the module refused (safely) rather than leaking
    # an Azure credential to github.com. The platform kept working and answered worse.
    #
    # SEVEN METHODS CARRY `repo` NOW, AND THE LAST THREE ARE WHAT CLOSED IT (#95). `clone_url`,
    # `list_branches`, `delete_branch` and `pr_for_head` let the product path READ another
    # repository and commit into it; `open_pr`, `pr_status` and `merge_pr` are the review-request
    # ceremony on top, and until they took a repository the module could open no pull request on
    # any vendor but GitHub. The rule is one rule everywhere: `""` means this adapter's own
    # repository, so no existing call site changed.
    #
    # THESE ARE READS, AND A READ HAS A THIRD ANSWER A WRITE DOES NOT:
    #
    #     None = I could not read.        [] / "" = I read, and there is nothing.
    #
    # Collapsing those is this codebase's most expensive defect class — an unreadable board has
    # read as an empty queue, an unparsed review as a rejection. "There are no `req/*` branches"
    # sends the product module on to mint a number; "I could not list them" must not. A provider
    # that genuinely cannot tell the two apart answers None, and says so in its own docstring.

    def list_branches(self, repo: str = "", *, prefix: str = "") -> list[str] | None:
        """Branch names in `repo` ("" = this adapter's own), or None if they could not be read.

        BARE NAMES — `req/0007-x`, never `refs/heads/req/0007-x`. Every other method on this port
        takes a bare name (`open_pr(head=…)`, `create_tag(ref=…)`, `dispatch_workflow(ref=…)`) and
        each provider adds its own spelling back; handing refs out here would make every caller
        strip a prefix that only one vendor uses.

        `prefix` is a STRING prefix, not a path segment: `req/` matches `req/0007-x`, and `req`
        would also match `requirements-cleanup`. It exists so the filtering happens at the server
        — a documentation repository with a thousand branches must not be paged through a client
        that wants nine of them — so it is a narrowing, never a promise about shape.

        `[]` = the repository was read and nothing matches. `None` = it could not be read.
        """
        ...

    def delete_branch(self, name: str, *, repo: str = "") -> bool:
        """Delete a branch. True when it is GONE, False when it may still be there.

        THE ANSWER IS THE POST-CONDITION, NOT THE ACT, and that is the decision worth arguing.
        The caller is a convergence sweep: `land_open_proposals` deletes a `req/*` branch whose
        pull request already merged, so that the next hourly pass stops re-proposing work that is
        in the base. What it needs to know is "is that branch still going to be here next hour",
        which is a fact about the repository, not about who removed it. So a branch that was
        already gone answers True — the sweep converges, and a retried activity is a no-op rather
        than an error (D-16). Providers log the two cases apart even though they return the same.

        WHAT MUST NOT COLLAPSE IS ALREADY-GONE AGAINST REFUSED, and here they cannot: refused is
        False. A protected branch, a missing scope, an unreachable server — all False, all meaning
        the branch is still there and the sweep will see it again. GitHub makes that easy to get
        wrong: `DELETE git/refs/heads/<b>` answers 422 for a branch that does not exist and 403
        for one it will not touch, and both exit non-zero, so a provider reading the exit status
        alone reports every refusal as a successful cleanup, for ever, silently.

        NEVER RAISES. Nothing downstream of a failed branch cleanup should stop: the requirement
        landed, the leftover ref is untidiness. A False and a log line is the whole remedy.
        """
        ...

    def pr_for_head(self, head: str, *, repo: str = "") -> str | None:
        """The most recent pull request opened FROM branch `head`, as a URL — in ANY state.

        ANY STATE, because the question this answers is idempotency: has this branch ever been
        proposed? A closed or merged pull request is still an answer of yes, and re-opening a
        second one for the same work is what the caller is trying not to do. That is deliberately
        wider than the `open_pr` implementations' own private lookup, which asks the narrower
        question "is one OPEN right now" and must stay narrow — an abandoned PR is not a reason to
        refuse to open a fresh one.

        `""` = the repository was read and no pull request was ever opened from that branch.
        `None` = it could not be read. A caller that writes `if not pr: create_one()` puts those
        back together and will file a duplicate on a transient error; the check is `is None`.

        WHAT THIS DOES NOT SAY IS WHICH STATE THE PULL REQUEST IS IN, and one caller needs that:
        the proposal sweep treats a MERGED pull request on a surviving branch ("done work") the
        opposite way from an open one ("finish it"). `pr_status` answers exactly that, and now
        takes a repository too — so the two are asked together about the documentation repository
        rather than this one being given a `state` argument its `str | None` return could not
        report back.
        """
        ...

    def open_pr(self, *, head: str, base: str, title: str, body: str, repo: str = "") -> str:
        """Open a pull request in `repo` ("" = this adapter's own); return its URL.

        `repo` IS HERE FOR THE REASON `clone_url`'S IS — the caller is asking about a different
        repository. The product module proposes a requirement in the DOCUMENTATION repository,
        which is not the code the job is changing, and while this was bound to `self.repo` it had
        no way to say so: it shelled out to `gh`, and on any other vendor the review request was
        refused rather than opened (#95).

        THE IDEMPOTENCY LOOKUP IS SCOPED TO THE SAME REPOSITORY THIS WRITES TO. Both providers
        check for an already-open pull request from `head` before creating one (D-16 — a retried
        activity must not double-file), and that check has to follow `repo`. Aimed at the
        adapter's own repository it would find nothing on a docs repository, create a second
        pull request for work already in flight, and the duplicate would be ours.

        THE OPEN ONE IS ANSWERED AND BROUGHT UP TO DATE (#304). Every row replaces its title and
        description with the ones this call was handed before returning it. A retried activity
        hands the same text, so the update changes nothing. A LATER ATTEMPT on the same head hands
        a different one — a new review, new gates, a new cost, about the commit that is now the
        head — and while the reuse returned without looking, a job that ran twice merged the
        second attempt's commit under the first attempt's review: under `merge_policy: human` the
        body is what a person approves the merge on. A refused update is not an exception, for
        `set_pr_body`'s reason — the pull request exists and the work is pushed — and it is not
        silent either: the row logs `BEEVERFORGE_PR_BODY_REFUSED` and answers the URL.

        RAISES when no pull request could be opened, and that is deliberate where the reads next
        door answer None. There is no value here that could mean "I could not tell": a caller
        given "" would have to decide whether a review request exists, and the one thing this
        must never do is let a failure read as "PR opened". The product path catches the raise and
        says exactly what is true — the text is committed and pushed, the review request is not
        open — which is the answer a person can act on.

        A ROW THAT DECLARES `links_work_items = True` ALSO TAKES `work_items: Sequence[str]` (#515):
        the card's number as that forge's own item, which it attaches the pull request to. The
        signature above is NOT widened — a declaration is asked through `FORGE`, as
        `closing_keyword` is (`contracts/item_space.py::links_work_items`) — because the job hands
        the argument only to a row that declares it, on a card the forge owns. A row that declares
        nothing is called exactly as before.

        A WRAPPER AROUND A FORGE MUST FORWARD THE DECLARATIONS, `closing_keyword` and
        `links_work_items` alike, together with `open_pr`: a declaration the wrapper does not
        forward reads as one the row never made, so the card is named in the pull request and not
        attached to it, and nothing raises."""
        ...

    def review_pr(self, *, pr: str, event: ReviewEvent, body: str) -> None:
        """Post a review on the PR (the reviewer's verdict, as a real review)."""
        ...

    def request_reviewers(self, *, pr: str, reviewers: list[str]) -> None:
        """Request human reviewers (the default human-on-PR path)."""
        ...

    def merge_pr(self, *, pr: str, repo: str = "", head: str = "") -> None:
        """Trigger a merge (only on the `auto` policy; the pipeline reacts, e.g.
        staging deploy). Never reachable for a bot whose token lacks the right.

        `head` IS THE COMMIT THE CALLER CHECKED, when it checked one: the forge merges that commit
        or refuses, and never a commit pushed after the check (an armed merge would otherwise take
        whatever the branch holds when its checks end). Empty merges the branch as it stands,
        which is what every caller did before it existed. A caller passes it only when set, so a
        forge written before it keeps working for the callers that have none.

        THE JOB'S OWN MERGE NAMES ONE ON A FORGE THAT SAYS `arms_a_named_head = True` (the local
        forge, whose merge is made while the caller waits). GITHUB CANNOT: an armed auto-merge is
        not held to a commit — GitHub checks `expectedHeadOid` when it is enabled, and a writer's
        later push keeps it armed — so `GitHubForge` says `arms_a_named_head = False` and
        `pins_its_merge_at_once = True`; the machine does not arm there, and the merge watch lands
        the checked head at once when its checks pass. Azure DevOps cannot arm a pinned merge
        either, so the machine does not arm auto-complete there and the watch completes the checked
        head at once when the policies pass.

        `repo` DISAMBIGUATES A BARE REF, AND A PULL REQUEST THAT NAMES ITS OWN REPOSITORY WINS
        OVER IT. That is not a design choice, it is what both vendors do, measured on both
        (2026-08-06):

            gh pr view <url of A#6> --repo <B>        answered A#6, silently ignoring --repo
            gh pr view 2 --repo <B>                   answered B#2 — the ref alone is ambiguous
            GET git/pullrequests/13  (project-scoped)  answered the PR's own repository

        So `repo` is what makes a bare `13` or `#4` addressable at all, and a caller holding a URL
        may pass it anyway — the product path does, because the intent belongs on the line. What
        it can never do is REDIRECT a pull request that already knows where it lives, which is the
        one reading of this argument that could merge the wrong thing.

        TRIGGERING IS NOT MERGING. GitHub arms `--auto` for the branch as it stands (no head), and
        merges a named head at once or refuses; Azure DevOps arms auto-complete and completes
        ASYNCHRONOUSLY (measured: the arming PATCH answered `active` and the PR read `completed`
        seconds later). Nothing here verifies its own result — a caller that needs the verdict
        reads `pr_status` back, and must expect to poll for it."""
        ...

    def close_pr(self, *, pr: str, reason: str = "") -> None:
        """Close a pull request WITHOUT merging it (#68) — the human answered `discard`.

        NOTHING IS DELETED. The branch and its commits stay exactly where they are, so a discard
        is reversible: somebody can reopen the PR or cut a new one from the same work. That is why
        this needs no password gate, unlike a production release — and it is worth stating on the
        port, because the word 'discard' promises more destruction than the operation performs."""
        ...

    def pr_merged(self, *, pr: str) -> bool:
        """Whether the PR has actually been merged — the immediate post-merge check the
        auto-merge path uses to tell an armed --auto (still pending CI) from a real merge."""
        ...

    def pr_status(self, *, pr: str, repo: str = "") -> str:
        """The PR's lifecycle state for the durable merge-watch: "merged" | "closed" |
        "open". "closed" = a human closed it WITHOUT merging, so the watch must stop and
        hand back (ADR-0007) instead of polling until the merge deadline.

        `repo` follows the same rule as `merge_pr`'s — it disambiguates a bare ref, and a pull
        request that names its own repository wins over it.

        THE SECOND CALLER IS THE PROPOSAL SWEEP, and it is why this had to widen (#95). Given a
        `req/*` branch that still exists and a pull request that exists, "merged" and "open" lead
        to opposite acts: delete the leftover branch, or finish the merge. `pr_for_head` answers
        WHETHER a branch was ever proposed and deliberately not which state it is in, so without
        this the sweep could see every stuck proposal on a docs repository and act on none of them.

        RAISES rather than guessing when the state cannot be read. "open" would send the sweep on
        to merge something already merged, "merged" would drop a live proposal out of its
        attention for ever; both are worse than a retry."""
        ...

    def disable_auto_merge(self, *, pr: str) -> None:
        """Disarm a previously-armed auto-merge (best-effort) — used when a CI-repair pass
        adds a gate suppression and the change must go to a human, not auto-merge on green.

        BEST-EFFORT MEANS THE CALLER THAT NEEDS IT GONE READS IT BACK: before an agent's work is
        pushed to a pull request, `withdraw_before_a_push` calls this and then asks
        `auto_merge_armed`, and pushes nothing on an arming it cannot confirm withdrawn."""
        ...

    def pr_ci_status(self, *, pr: str) -> str:
        """Aggregate the forge-side CI state for the PR's head, in five words for four cases:

            "failure"    a check that BLOCKS the merge failed — a build, or a gate a person
                         settles; `pr_checks`' rows say which
            "advisory"   checks ran, and not one of them can stop the merge (optional, not
                         required) — whatever they say
            "none"       nothing ran: no check reported, or every optional one was skipped
            "pending"    a blocking check is still running or queued
            "success"    every blocking check passed, or was skipped by the repository's own
                         rules (a path filter this diff does not match) — as branch protection
                         reads a skipped required check

        "none" USED TO ALSO MEAN "checks ran and none gates the merge" (#184), so a pull request
        nothing had looked at read like one whose optional checks all ran. The first is not green:
        the merge watch waits on it, says it, and never merges it by itself. The durable workflow
        reads the same five words from `contracts/checks.py::decide` over `pr_checks`' rows, and a
        forge's aggregate and that reading agree for the same facts."""
        ...

    def failed_ci_logs(self, *, pr: str) -> str:
        """The (redacted, tail-truncated) logs of the PR's FAILING BLOCKING BUILDS — the runs its
        failing blocking `code` checks name — fed to the agent as the repair input so it fixes
        the CI like a developer would. Empty if no such build is failing or its logs are
        unavailable.

        NEVER ANOTHER RUN'S LOG (#184). The log is what makes a red check repairable, so a log
        that is not the red build's own — every failed run on the branch, a run a status's link
        points at — is a blind repair with a log in hand. A forge that types its rows has its log
        read as evidence about its `code` rows only. A row that can re-run failed jobs
        (`rerun_failed_of`, #756) re-runs the failed jobs of the builds this chooses."""
        ...

    def pr_diff(self, *, pr: str, repo: str = "", max_chars: int = 60000) -> str | None:
        """The pull request's own changes as a unified diff — or None when it could not be read.

        THE FACT THIS PORT NEVER HAD, and the one the tech-lead is asked about most (#171). It can
        read a PR's STATE, its checks, its failing logs and its merge SHA; it could not read what
        the pull request actually CHANGES. So "can I merge this?" was answered from a stored review
        verdict written by a different pass at a different time — which is why #153 happened at
        all: it quoted a two-hour-old rejection and recommended discarding the work that had
        already fixed it. A human tech-lead re-reads the diff. This one could not.

        THE OPTION TYPE CARRIES THE WHOLE MEANING, and it is this port's own existing rule:

            None   could not look — no credential, refused, unreachable
            ""     looked, and there are no changes

        Those are opposite facts. Collapsing them is how a failed read becomes a claim about
        somebody's pull request, which is the discipline every read on this port already keeps.

        `repo` disambiguates a bare ref exactly as `pr_status`'s does. `max_chars` is the caller's
        bound: a large diff can dwarf every other fact it is shown beside, so it is TRUNCATED
        rather than refused, and the truncation says so in the text — a diff that stops mid-hunk
        with no marker reads as a change that ends there.
        """
        ...

    def pr_body(self, *, pr: str, repo: str = "") -> str | None:
        """The pull request's description as it stands — or None when it could not be read.

        THE PLATFORM WRITES THIS BODY AND COULD NEVER READ IT BACK (#187). It opens the pull
        request with a description that carries the review verdict, and every later pass rewrote
        the code underneath it while the text stayed exactly as first published. So the PR itself
        — where a reviewer naturally goes, and the ONLY surface a collaborator without the panel
        token has — presented a verdict about code that no longer existed as if it were current.

        The same option type as every other read on this port: None is "could not look", "" is a
        pull request whose description is genuinely empty. Amending from a failed read would
        replace somebody's description with a body built from nothing.
        """
        ...

    def set_pr_body(self, *, pr: str, body: str, repo: str = "") -> bool:
        """Replace the pull request's description. True when the forge accepted it.

        FALSE IS NOT AN EXCEPTION, for the reason `merge_pr`'s refusal is not: the caller is
        annotating a fact somewhere else, and a forge refusing a description edit must never fail
        the pass that was doing the work. It must also never be SILENT — a caller that ignores
        this returns to a body that still reads as current.
        """
        ...

    def pr_checks(self, *, pr: str) -> list[dict]:
        """Every check on the PR as {name, bucket, state} — the per-check detail behind
        `pr_ci_status`'s aggregate, for the panel's "what ran" view. Empty if none.

        A ROW MAY ALSO SAY WHAT ITS CHECK IS (#184, `contracts/checks.py`), and a forge whose rows
        do declares `checks_are_typed = True` on its class:

            blocking   bool — can this check stop the merge? An optional one is `False`.
            kind       "code" (a change to the files can turn it green) | "process" (a person
                       settles it on the forge: a linked item, a comment, a reviewer, a CLA) |
                       "unknown" (this forge cannot tell)
            remedy     for a `process` check, what that person does — in the forge's own words
            url        where a person reads the check

        The merge watch decides from those rows in ONE table, for every forge: only a blocking
        check about code, with a failing log (`failed_ci_logs`), is ever handed to a repair pass.
        An empty list is "nothing ran"; rows that are all `blocking: False` are "advisory".
        NOT A NEW METHOD AND NOT A REQUIRED ONE: a forge that does not declare it keeps working —
        its aggregate is taken as what blocks, its kind reads `unknown`, and the same table
        applies. A forge that DOES declare it raises when the checks cannot be read, because `[]`
        from it means "nothing gates this merge".

        A FORGE WITH NO CI SAYS SO with `checks_never_run = True` (`contracts/checks.py::
        declares_no_checks`): its `[]` is then the whole answer, and the merge watch does not wait
        on "nothing ran" there. Only the local forge declares it."""
        ...

    def merge_commit_sha(self, *, pr: str) -> str | None:
        """The SHA of the commit the PR merged into the base as — the exact commit the
        post-merge deploy runs on (ADR-0005). None if the PR isn't merged yet."""
        ...

    def deploy_run_status(self, *, sha: str, workflow: str) -> tuple[str, str | None]:
        """Observe the deploy workflow's run on commit `sha`: ("success"|"failure"|
        "pending"|"none", run_url). "none" = no run found yet for that workflow+sha (it
        may not have been dispatched). The deploy-watch polls this and only NOTIFIES —
        it never gates (ADR-0005)."""
        ...

    def dispatch_workflow(self, *, workflow: str, ref: str) -> None:
        """Trigger a `workflow_dispatch` CI workflow on `ref` — the on-demand e2e run an
        `e2e`-labelled ticket kicks off (ADR-0008). The platform then watches it via
        `latest_run` and reports pass/fail; it never implements anything."""
        ...

    def latest_run(self, *, workflow: str) -> dict | None:
        """The most recent run of `workflow` — {id, status, conclusion, url, created_at} — so
        the e2e-ticket can poll the run it just dispatched to completion. None if none."""
        ...

    def disabled_ci_paths(self, repo: str = "") -> list[str] | None:
        """Repo-relative paths of CI definitions the FORGE reports as switched off — or None
        when this provider cannot say (#117).

        THREE ANSWERS, NOT TWO, and the middle one is the whole point. `None` means "I could not
        find out"; `[]` means "I asked and none are disabled". Collapsing them would make a forge
        that cannot answer indistinguishable from a repository whose pipelines are all live, which
        is the shape that produced this method.

        WHY IT EXISTS. `onboarding/infer.py` is offline and vendor-neutral by design: it reads
        files. On disk a retired workflow is byte-identical to a living one, so the pilot's
        proposal carried `uv run bandit -c pyproject.toml -r src` read verbatim from a `ci.yml`
        whose forge state is `disabled_manually` — cited as "observed from ci.yml", with full
        confidence, and the box proof then failed on a gate the client had deliberately turned
        off. The inference cannot know; the ONBOARDING has a forge and can ask.

        The next deployment makes it worse rather than better: an enterprise arrives with years of
        retired pipelines sitting beside the living ones, in the same directory, under the same
        extension.

        A PROVIDER THAT CANNOT ANSWER RETURNS None AND IS NOT WRONG. It costs the client a
        question they must answer themselves, which is what they had before; returning `[]`
        instead would cost them a silent false claim, which is what this fixes.
        """
        ...

    # ---- the merge-watch's three, which were never written down (ADR-0049 D4) --------------
    #
    # THEY WERE OFF THE PORT AND CALLED BY NAME ANYWAY. `activities.pr_mergeable_state`,
    # `update_pr_branch` and `force_merge_pr` reach for these on whatever the registry built, with
    # no `getattr` and no fallback — so a row without them does not degrade, it raises
    # `AttributeError` inside the durable merge-watch, after the agent has run and the pull request
    # is open. All three shipped rows have had them all along; only one vendor's own test said so.
    #
    # THEY ARE NOT OPTIONAL CAPABILITIES and must not be written as ones: an optional capability is
    # a thing the caller can do without. The watch cannot.

    def mergeable_state(self, *, pr: str) -> str:
        """Whether this pull request can be merged RIGHT NOW, in four words:

            clean    it would go in as it stands
            behind   the base moved; a rebase or an update would fix it
            dirty    something is in the way — a conflict, a tree, a branch that is gone
            unknown  the state could not be read

        NEVER RAISES, and that is a contract rather than a courtesy: the activity that calls this
        has no `try` around it, so a row that raised would take down a watch every other row
        survives. GitHub answers `unknown` on an error for exactly this reason.

        `dirty` IS A JUDGEMENT A PERSON HAS TO ACT ON, so a row that knows why should leave the
        reason where the caller can find it — the pull request's own record — rather than in a log
        line nobody reads."""
        ...

    def update_branch(self, *, pr: str) -> bool:
        """Bring a `behind` head up to date with its base. True when it was accepted.

        BEST-EFFORT BY DESIGN: the loop bounds it and falls back to waiting, so a False is an
        ordinary answer. What it may never do is report success without having moved anything."""
        ...

    def force_merge(self, *, pr: str) -> None:
        """Merge NOW, past whatever gate is holding it — the executable option a person picks when
        a pull request keeps starving behind a busy base.

        RAISES when even that is refused, so the job stays parked rather than reporting delivered
        work over a base that never moved. On a forge with no gate to bypass this is simply the
        merge, and saying so is better than inventing a second way to write somebody's
        repository."""
        ...

    def latest_tag(self) -> str | None:
        """The latest release tag (for the prod version picker), or None."""
        ...

    def create_tag(self, *, tag: str, ref: str) -> None:
        """Cut a release tag at `ref` (the prod trigger, D-12). MUST be idempotent:
        a retry when the tag already exists is a no-op, never a duplicate/error —
        the durable runtime auto-retries activities (ADR-0001 D-16)."""
        ...


@runtime_checkable
class RepositoryCreatingForge(Protocol):
    """A forge that can CREATE a repository in a client's organisation.

    A SEPARATE PROTOCOL, ON PURPOSE — the `ConfirmingChannel` pattern, for the same reason. The
    core surface above is what the platform needs of every forge; this is a capability only some
    have, and some deployments will deliberately withhold it. Folding it into `ForgeAdapter` would
    make every adapter and every test double claim an ability they may not have, and a check that
    lies is worse than one that says no. Callers ask `can(forge, "create_repository")`
    (`contracts/forge_capabilities.py`, #1299) and say so plainly when the answer is no.

    WHY THE CORE NEEDS IT AT ALL — the justification the three-method rule demands. #99 slice 2b:
    the product role must write requirements somewhere, and `ProductConfig.docs_repo` is required
    because *"a product module with nowhere to write requirements is not a configuration, it is a
    mistake."* The product owner decided where that somewhere is (2026-08-07): *"sempre na org
    do cliente. Definimos que se o cliente não tiver um repositório de contexto temos que criar
    um."*

    Measured before it was written: nothing in `sdlc/` created or cloned a repository. So a client
    who already has a context repository could be onboarded and a client who did not could not be
    — which is most of them, and it is the first hour of the engagement.

    IT IS THE MOST CONSEQUENTIAL THING THIS PLATFORM ASKS OF A CREDENTIAL. Everything else edits
    inside a repository somebody already pointed us at; this makes a new one in their
    organisation, under their name, visible to their whole company. The caller gates it on an
    explicit yes — the protocol does not, because a protocol that enforced consent would be two
    concerns in one seam and the gate belongs where the human is.
    """

    def create_repository(self, *, name: str, private: bool = True,
                          description: str = "", template: str = "") -> tuple[str, bool]:
        """`(repo, created)` — the `owner/name` that now exists, and whether WE made it.

        `template` is the repository template the person named (`owner/name`), when the new
        repository is to start from one; empty asks for an empty repository. A forge that cannot
        create from a template refuses by name rather than silently making an empty one.

        IDEMPOTENT, AND THE SECOND VALUE IS WHY. A repository that already exists is the expected
        case, not a failure: a client may have made it themselves, an earlier onboarding may have
        made it, or this may be a retry of an activity the durable runtime is re-running. So
        "already there" returns normally — and says so, because "we created a repository in your
        organisation" and "we found the one you already had" are different sentences to a client,
        and only one of them needs to be in an email.

        RAISES when it cannot tell. A refusal that reads as success would have the onboarding
        report a repository nobody can push to, and the first sign would be the product role
        failing to write a requirement an hour later, in a message about something else.
        """
        ...


class GatesNotListed(RuntimeError):
    """A row's way to say WHY its gates could not be listed: raised from `merge_gates`, carrying
    one sentence for the person reading the diagnostic (#206).

    OPTIONAL, AND ONLY FOR A REASON THE ROW ALONE KNOWS. "The read failed" sends somebody to look
    for a failure, and on the forge that needed this nothing had failed: the branch was protected
    by rules its vendor shows only to an administrator, and what to do about that — set them
    where read access can see them — is knowledge no generic sentence has. A row with nothing
    to add keeps answering `None`. Modelled on `tracker/base.py::BudgetUnreadable`, which carries
    the vendor's words to the same reader for the same reason."""


def merge_gates_of(forge: object, base: str) -> list[dict] | GatesNotListed | None:
    """The gates `forge`'s repository puts on every merge into `base`, as rows — or `None` when
    they cannot be listed ahead of a pull request (#184).

    A ROW CAPABILITY, NOT A PORT METHOD. A forge that can enumerate its gates before any pull
    request exists answers `merge_gates(base=...)` with the same typed rows `pr_checks` carries,
    minus a state — `{name, blocking, kind, remedy}` — and `[]` for "asked, and there are none".
    It is asked through `FORGE`, the way `closing_keyword` and `checks_are_typed` are: the honest
    answer for a forge that has no such listing is an ABSENCE, and widening the Protocol would
    make every add-on and every double claim one.

    `None` IS TWO THINGS THE CALLER TREATS ALIKE: the row has no way to list them, or the read
    failed. Both mean "not known here", and neither may read as "there are none" — the diagnostic
    that asks says so instead. A test double is not an answer: only a list counts.

    A ROW THAT KNOWS WHY raises `GatesNotListed`, and it is handed on AS A VALUE (#206): still
    "not a list" to a caller that asks nothing more, so nothing written against the two answers
    above changes, and the reason is there for the one that says it to a person."""
    ask = FORGE.ask(forge, "merge_gates")
    if not callable(ask):
        return None
    try:
        rows = ask(base=base)
    except GatesNotListed as said:
        log.info("%s did not list the merge gates of %s: %s", type(forge).__name__, base,
                 str(said)[:300])
        return said
    except Exception as exc:  # noqa: BLE001 — an unreadable listing is not an empty one
        log.info("%s could not list the merge gates of %s (%s)", type(forge).__name__, base,
                 str(exc)[:160])
        return None
    return rows if isinstance(rows, list) else None


def required_pipelines_of(forge: object, base: str) -> list[str] | None:
    """The pipeline files whose build a merge into `base` requires, by their path in the repository
    — `[]` for "asked, and no build is required" — or None when this forge cannot say.

    A ROW CAPABILITY, asked as `merge_gates_of` is. The file that runs on a pull request does not
    always say so itself: on Azure Repos the branch policy names the build, and the `pr:` key of the
    file is ignored there. A pipeline that is no file of this repository is answered by a name no
    file has, so its reader says it as unread instead of leaving it out."""
    ask = FORGE.ask(forge, "required_pipelines")
    if not callable(ask):
        return None
    try:
        found = ask(base=base)
    except Exception as exc:  # an unreadable listing is not an empty one
        log.info("%s could not name the pipelines a merge into %s requires (%s)",
                 type(forge).__name__, base, str(exc)[:160])
        return None
    return found if isinstance(found, list) and all(isinstance(f, str) for f in found) else None


#: What a forge may say about one named check on a pull request's head commit (#1200).
HEAD_CHECK_STATES = ("success", "failure", "pending", "absent", "unreadable")


def head_sha_of(forge: object, pr: str) -> str:
    """The SHA of `pr`'s HEAD commit, or "" when it could not be read or this forge cannot read it
    (#1200). A row capability like `head_check_of`: the SHA the named check is asked of is the
    one the merge is then pinned to (`force_merge_at`), so the two reads cannot disagree."""
    ask = FORGE.ask(forge, "pr_head_sha")
    if not callable(ask):
        return ""
    try:
        sha = ask(pr=pr)
    except Exception as exc:  # a failed lookup is no head, never a guessed one
        log.info("%s could not read the head of %s (%s)", type(forge).__name__, pr,
                 str(exc)[:160])
        return ""
    return sha if isinstance(sha, str) and re.fullmatch(r"[0-9a-fA-F]{7,64}", sha) else ""


def head_check_of(forge: object, pr: str, check: str, head: str = "") -> str:
    """How the check named `check` stands on the HEAD commit of `pr`: `success` | `failure` |
    `pending` | `absent` (nobody reported it on this commit — a pass on an older one is absent) |
    `unreadable` (the read failed, or this forge cannot make it). With `head`, on that commit:
    the one `head_sha_of` read, so the merge can be pinned to the commit the check passed on.

    A ROW CAPABILITY, NOT A PORT METHOD, asked through `FORGE` as `merge_gates_of` is: a forge that
    does not read a commit's statuses has no answer, and the honest one is `unreadable`. Only
    `success` ever settles anything; every other word, this one's own failure included, leaves
    the merge where it was."""
    ask = FORGE.ask(forge, "pr_head_check")
    if not callable(ask):
        return "unreadable"
    try:
        said = ask(pr=pr, check=check, head=head) if head else ask(pr=pr, check=check)
    except Exception as exc:  # a failed lookup is unknown, never absent
        log.info("%s could not read %r on the head of %s (%s)", type(forge).__name__, check, pr,
                 str(exc)[:160])
        return "unreadable"
    return said if said in HEAD_CHECK_STATES else "unreadable"


#: How a review's comment names the commit it read: ``Commit: `<sha>` `` anywhere in a line or, at
#: the start of one, ``Commit `<sha>` `` with no colon: a sentence about a commit names none.
#: The sha may be a short one.
_READ_COMMIT = re.compile(r"(?:Commit:\s*|^[ \t]*Commit[ \t]+)`?([0-9a-f]{12,40})",
                          re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class Published:
    """One comment on a pull request, as a row hands it over to be read for a check's findings:
    the account that wrote it as a person may declare it, its text and when it was created."""

    author: str
    body: str
    at: str = ""


def findings_for_the_head(comments: Iterable[Published], *, marker: str, author: str, head: str,
                          theirs: Callable[[Published], bool]) -> tuple[str, str]:
    """`(the findings, "")` of a declared check among `comments`, or `("", why there are none)`.

    ONE RULE FOR EVERY ROW, because what it answers becomes an agent's work order. The comment
    counts only when its text starts with the marker, the declared account wrote it (`theirs`,
    which the row answers: how a vendor spells an account is its own), and its commit line
    (`Commit: <sha>`, colon or not) names the pull request's head: anybody can comment, and a
    review of an older commit is a review of code that is gone. The newest such comment by its
    creation wins; a review that edits its one comment in place names the head it read last."""
    marked = [c for c in comments if c.body.lstrip().startswith(marker)]
    if not marked:
        return "", f"no comment on the pull request starts with '{marker}'"
    written = [c for c in marked if theirs(c)]
    if not written:
        return "", (f"the comment that starts with '{marker}' was written by "
                    f"'{marked[-1].author or 'an unknown author'}', not by '{author}', the author "
                    f"the project declared for it")
    named_any = False
    for c in sorted(written, key=lambda c: c.at, reverse=True):
        named = [m.lower() for m in _READ_COMMIT.findall(c.body)]
        named_any = named_any or bool(named)
        if head and any(head.lower().startswith(n) for n in named):
            return c.body.strip(), ""
    if not named_any:
        return "", (f"the comment that starts with '{marker}' names no commit (`Commit: <sha>`), "
                    f"so it cannot be told to be about the pull request's head ({head[:12]})")
    return "", f"the comment that starts with '{marker}' {OLDER_HEAD} ({head[:12]})"
def can_pin_a_merge(forge: object) -> bool:
    """Whether `forge` offers the whole `pinned_merge` capability: the pinned merge, the head it
    pins to and the mergeability read made on that head (or all three methods of a row that
    declares nothing). The merge watch asks this before it stops at a pull request a forge cannot
    merge at a named commit."""
    return can(forge, "pinned_merge")


def force_merge_at(forge: object, pr: str, head: str) -> None:
    """Merge `pr` NOW, past its gates, ONLY IF its head is still `head` (#1200): the merge a named
    check settled, pinned to the commit that check passed on. A push that lands between the read
    and the merge makes the forge refuse it, and the next poll reads the new head.

    RAISES, as `force_merge` does, when the merge is refused — and when this forge cannot pin a
    merge to a head at all, or no head is given: merging unpinned is exactly the merge of an
    unchecked commit this exists to refuse."""
    pinned = FORGE.ask(forge, "force_merge_pinned")
    if not head:
        raise RuntimeError(f"no head commit to pin the merge of {pr} to — not merged")
    if pinned is None:
        raise RuntimeError(f"{pr} is not merged: the merge cannot be pinned to its head commit, "
                           f"because {cannot(forge, 'pinned_merge')}")
    pinned(pr=pr, head=head)


class TheHeadMoved(RuntimeError):
    """The forge did not merge a pull request at the commit it was asked to: its head is another."""


def complete_at(forge: object, pr: str, commit: str) -> None:
    """Ask the forge to merge `pr` AT `commit`, now, and at no other: the one merge request of a
    project whose setting is a read-commit merge. NOTHING IS ARMED AND NOTHING IS BYPASSED:
    the forge compares the commit with the pull request's head and reads its own rules, and what
    it answers is the answer.

    RAISES `TheHeadMoved` when the head is another commit, and any other refusal in the forge's own
    words. A request it took IS NOT A MERGE: the caller reads the pull request again. No commit is
    refused before anything is asked, and so is a forge that cannot name one (`complete_named` is
    a row capability, like `force_merge_pinned`)."""
    ask = FORGE.ask(forge, "complete_named")
    if not commit:
        raise RuntimeError(f"no commit was named for {pr}, so the forge was not asked to merge it")
    if not callable(ask):
        raise RuntimeError(f"{type(forge).__name__} cannot merge a pull request at a commit it is "
                           f"told, so it was not asked to merge {pr}")
    ask(pr=pr, head=commit)
class CannotNameTheCommit(RuntimeError):
    """A forge whose `merge_pr` predates the `head` keyword asked to merge one specific commit.
    Its old signature would accept the call only as a raw `TypeError`; this names what is missing
    and what happens instead, and says nothing was merged."""


def merge_pr_names_the_commit(forge: object) -> bool:
    """Whether `forge.merge_pr` declares `head` by name — the way the shipped rows do. Read from
    the signature, never by trying and catching (`says_delivered` is the same rule): `**kwargs` is
    not a declaration, because a row that swallows the keyword would merge unpinned; a callable
    whose signature cannot be read is taken to support it, and a test double is not a declaration.
    """
    import inspect

    method = getattr(forge, "merge_pr", None)
    try:
        declared = inspect.signature(method).parameters.get("head")
    except (TypeError, ValueError):
        return True
    return declared is not None and declared.kind in (
        inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)


def merge_pr_at(forge: object, *, pr: str, head: str = "") -> None:
    """`forge.merge_pr`, naming `head` when there is one: an add-on row written before the keyword
    is refused BY NAME rather than raising Python's `TypeError` in front of a person, and nothing
    is merged there. With no head it calls the row exactly as every caller did before it existed."""
    if not head:
        forge.merge_pr(pr=pr)  # type: ignore[attr-defined]
        return
    if not merge_pr_names_the_commit(forge):
        raise CannotNameTheCommit(
            f"this deployment's forge cannot merge {pr} at the commit that was checked: its "
            f"`merge_pr` takes no `head` keyword, so nothing was merged. Omit `head` to merge the "
            f"branch as it stands, or update the forge add-on's `merge_pr` to take `head` "
            f"(`beeverforge conformance-adapter` checks it).")
    forge.merge_pr(pr=pr, head=head)  # type: ignore[attr-defined]


@dataclass(frozen=True)
class ReviewComment:
    """One thing a person wrote on a pull request that still stands (#330).

    `path` and `line` are where it was written, or `""` and `0` for a comment on the whole pull
    request. `url` is where a reader can find it on the forge. `thread` is the forge's id of the
    review thread it was written in (#1271), which `reply_to_thread_of` and `resolve_thread_of`
    act on, or `""` for a comment in no thread. `bot` is True only where the forge says a program
    wrote it (#1273): a row that cannot tell leaves it a person's."""

    author: str
    body: str
    path: str = ""
    line: int = 0
    url: str = ""
    thread: str = ""
    bot: bool = False


class CommentsNotListed(RuntimeError):
    """Why a pull request's review comments could not be listed, in one sentence (#330).

    NEVER AN EMPTY LIST. "No comments" reads as "nothing to do", and a forge that could not look
    has not said that. Handed on AS A VALUE by `review_comments_of`, like `GatesNotListed`."""


def review_comments_of(forge: object, pr: str) -> list[ReviewComment] | CommentsNotListed:
    """The comments people left on `pr` that still stand, or why they could not be listed (#330).

    A ROW CAPABILITY, NOT A PORT METHOD, asked through `FORGE` like `merge_gates`. A row that keeps
    review threads answers `review_comments(pr=...)`:
      · only what still stands: an unresolved thread, or a person's request for changes that
        has not been withdrawn;
      · never the platform's own, which the blocking review loop already feeds back;
      · `[]` for "asked, and there are none".
    A row without the method is answered BY NAME. So is a read that failed: an unreadable listing
    is not an empty one. A test double is not an answer: only a list counts."""
    name = display_name(forge)
    ask = FORGE.ask(forge, "review_comments")
    if not callable(ask):
        return CommentsNotListed(cannot(forge, "review_comments"))
    try:
        rows = ask(pr=pr)
    except CommentsNotListed as said:
        return said
    except Exception as exc:  # noqa: BLE001 — an unreadable listing is not an empty one
        log.info("%s could not list the review comments on %s (%s)", type(forge).__name__, pr,
                 str(exc)[:160])
        return CommentsNotListed(f"{name} could not list the review comments on this pull "
                                 f"request ({str(exc)[:160]})")
    if not isinstance(rows, list) or not all(isinstance(r, ReviewComment) for r in rows):
        return CommentsNotListed(f"{name} answered something that is not a list of comments")
    return rows


class ThreadActFailed(RuntimeError):
    """Why a forge did not reply on a review thread, or did not resolve it, in its own words
    (#1272). Raised by a row, and handed on AS A VALUE by the two functions below."""


@dataclass(frozen=True)
class ThreadAct:
    """What became of one act on a review thread (#1272).

    `done`: the thread carries the reply, or is resolved, by this call or an earlier one.
    `failed`: the forge was asked and it did not happen; `why` is the forge's reason.
    `unsupported`: this forge has no such act. Nothing was asked and nothing failed."""

    outcome: Literal["done", "failed", "unsupported"]
    why: str = ""

    @property
    def done(self) -> bool:
        return self.outcome == "done"


def reply_to_thread_of(forge: object, *, pr: str, thread: str, body: str) -> ThreadAct:
    """Leave `body` as a reply on the review thread `thread` of `pr` (#1272).

    A ROW CAPABILITY, NOT A PORT METHOD, like `review_comments` and `rerun_failed`: a forge whose
    threads the platform cannot answer has no `reply_to_thread`, and says `unsupported`.

    REPEATING IT IS ONE REPLY. A row answers True for a thread that already carries this text
    from this credential, and writes nothing: a pass that stopped halfway is run again."""
    return _on_a_thread(forge, "reply_to_thread", "reply on", pr, thread, body=body)


def resolve_thread_of(forge: object, *, pr: str, thread: str) -> ThreadAct:
    """Mark the review thread `thread` of `pr` resolved (#1272), as `reply_to_thread_of` acts: a
    thread already resolved, by anybody, is `done`."""
    return _on_a_thread(forge, "resolve_thread", "resolve", pr, thread)


def _on_a_thread(forge: object, method: str, verb: str, pr: str, thread: str,
                 **also: str) -> ThreadAct:
    """The one way both acts are asked. NEVER RAISES, AND NEVER A SUCCESS NOBODY GAVE: only `True`
    is `done`, so a row that answered nothing, or a test double, is a failure with a reason."""
    ask = asked(forge, method)
    if ask is None:
        return ThreadAct("unsupported", cannot(forge, "answer_threads"))
    try:
        said = ask(pr=pr, thread=thread, **also)
        why = "" if said is True else "it did not say the act was done"
    except Exception as exc:  # noqa: BLE001 — a thread nobody could answer is a value, not a crash
        why = str(exc)[:300] or type(exc).__name__
    if not why:
        return ThreadAct("done")
    log.warning("%s could not %s the review thread %s of %s: %s", display_name(forge), verb,
                thread, pr, why)
    return ThreadAct("failed", why)


class RerunRefused(RuntimeError):
    """Why a forge did not re-run a pull request's failed jobs, in the forge's words (#756).

    "COULD NOT", NEVER "NOTHING TO RE-RUN" (lesson §2). A 403 for an App without `Actions: write`,
    or a run still in progress, leaves the check as red as it was; a caller that read the refusal
    as `[]` would wait for a re-run that was never started. Handed on AS A VALUE by
    `rerun_failed_of`, like `GatesNotListed` and `CommentsNotListed`."""


class Reran(list[str]):
    """The names of the checks a forge re-ran, and `left`: the red checks it did not re-run
    because their run was past the ones whose failing log was read (#756).

    A LIST, so every caller and every row that answers a plain list of names reads it as before;
    `left` is the one thing more. GitHub reads the failing logs of the first two red runs, and
    re-runs those two only: a third run is neither read nor re-run, and stays red when the checks
    are read again. That is not a refusal (refusing would launch the agent at once on the first
    two's logs, which named no changed file), but it is not "every red check was re-run" either,
    and a comment that names only the re-run checks lets the reader believe it was (lesson §9;
    the re-review on c4f591b, 2026-10-20)."""

    def __init__(self, names: Iterable[str] = (), *, left: Iterable[str] = ()):
        super().__init__(names)
        self.left: list[str] = list(left)


def rerun_failed_of(forge: object, pr: str) -> Reran | RerunRefused | None:
    """Re-run the failed jobs of `pr`'s red blocking checks: the names of the checks re-run, why
    the forge refused, or `None` when the row cannot re-run anything (#756).

    A ROW CAPABILITY, NOT A PORT METHOD, asked through `FORGE` like `merge_gates` and
    `review_comments`. The core calls it — the CI repair re-runs a red check that names no
    changed file before paying an agent to repair it — so it is not a provider feature leaking
    into a port (CONTRIBUTING, "Widening a port because a provider has a feature"). Two rows
    answer it today (GitHub Actions' `run rerun --failed`, Azure Repos' re-queue of a failed
    build policy), so it stays optional: a Protocol method would make the local forge, every
    add-on and every test double claim a re-run they cannot make.

    THE ANSWERS:
      · `None` — no callable `rerun_failed` on the row: nothing was asked, repair as before;
      · a `Reran` — the names of the checks whose failed jobs the forge re-ran, and in `left`
        the red checks it left past its bound (empty for a row that answers a plain list); `[]`
        is "asked, and nothing was re-runnable", which callers treat as NOT re-run;
      · `RerunRefused` — the forge refused, or raised anything else (wrapped, its words kept), or
        answered something that is not a list of names. The call WAS made, so this is not `None`:
        a test double (`MagicMock`) lands here, and is never read as a success."""
    ask = FORGE.ask(forge, "rerun_failed")
    if not callable(ask):
        return None
    try:
        names = ask(pr=pr)
    except RerunRefused as said:
        log.info("%s refused to re-run the failed jobs of %s: %s", type(forge).__name__, pr,
                 str(said)[:300])
        return said
    except Exception as exc:  # noqa: BLE001 — a re-run that raised is a refusal, not "nothing to re-run"
        log.info("%s could not re-run the failed jobs of %s (%s)", type(forge).__name__, pr,
                 str(exc)[:300])
        return RerunRefused(f"{display_name(forge)} could not re-run the failed jobs "
                            f"({str(exc)[:300]})")
    left = names.left if isinstance(names, Reran) else []
    if not isinstance(names, list) or not all(isinstance(n, str) for n in [*names, *left]):
        log.info("%s answered a re-run of %s with %s, not a list of check names",
                 type(forge).__name__, pr, type(names).__name__)
        return RerunRefused(f"{display_name(forge)} answered something that is not a list of "
                            "re-run checks")
    return Reran(names, left=left)


def failed_steps_of(forge: object, pr: str) -> list[str] | None:
    """The names of the steps that failed in `pr`'s red blocking builds, as their pipeline names
    them, each once — or None when this forge cannot say, or could not be read.

    A ROW CAPABILITY, asked as `rerun_failed_of` is. What a red build means turns on WHICH step was
    red: a dependency audit, a secret scan and a test each want another answer, and the failing log
    alone says it only to somebody who knows that forge's log format."""
    ask = FORGE.ask(forge, "failed_steps")
    if not callable(ask):
        return None
    try:
        names = ask(pr=pr)
    except Exception as exc:  # a step nobody could read is "cannot say", never "none failed"
        log.info("%s could not name the failed steps of %s (%s)", type(forge).__name__, pr,
                 str(exc)[:160])
        return None
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return None
    return list(dict.fromkeys(n for n in names if n.strip()))


def rerun_check_of(forge: object, pr: str, name: str) -> Reran | RerunRefused | None:
    """Run the declared check `name` of `pr` again (#1206): the names re-run, why the forge
    refused, or `None` when the row has no `rerun_check`. Answered as `rerun_failed_of` answers: a
    refusal is a value, never an exception; an answer that is not a list of names is a refusal;
    and `[]` is "asked, and nothing could be re-run", which the caller says as such.

    NOT `rerun_failed_of` WHEN THE ROW HAS NO `rerun_check` (review of #1334): that re-runs the
    failed jobs of the pull request's red BUILDS, which a declared check is not, so it re-ran
    nothing of the review — or other checks, answered under the review's name as its re-run."""
    ask = asked(forge, "rerun_check")
    if ask is None:
        return None
    try:
        names = ask(pr=pr, name=name)
    except RerunRefused as said:
        return said
    except Exception as exc:  # a re-run that raised is a refusal, not "nothing"
        return RerunRefused(f"{display_name(forge)} could not re-run '{name}' "
                            f"({str(exc)[:300]})")
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return RerunRefused(f"{display_name(forge)} answered something that is not a list of "
                            "re-run checks")
    return Reran(names)


def description_ceiling(forge: object) -> tuple[int, Callable[[str], int]] | None:
    """The longest description `forge` accepts, and how it counts — or None: no declared limit.

    A FORGE THAT LIMITS A DESCRIPTION DECLARES THE LIMIT AND ITS UNIT (#627): `description_limit`,
    an int, and `description_length`, the function that counts in the vendor's unit (Azure Repos:
    UTF-16 code units, #433; `len` when only the limit is declared). THE COMPOSER FITS TO IT: the
    machine writes the body and knows which of its rows matter, so it gives up the objective
    first, which the card holds whole, then the oldest pass lines, and keeps the checks, the
    `Cost:` line, the review and the newest pass — a cut from the end knows none of that. AND
    THE ADAPTER'S OWN CUT STAYS THE BACKSTOP, the vendor's guarantee against a refusal, which a
    fitted body passes through untouched.

    Read through `FORGE`, like `closing_keyword`: a row that declares nothing has no limit, and a
    test double or a non-int is not a declaration."""
    limit = FORGE.ask(forge, "description_limit")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
        return None
    measure = FORGE.ask(forge, "description_length")
    return limit, measure if callable(measure) else len


def longest_that_fits(fits: Callable[[int], bool], most: int) -> int:
    """The largest room up to `most` whose text `fits`, or 0. Only a room it measured is answered,
    so a text a cut line makes longer than the one above it is never handed over the limit."""
    lo, hi = 0, most
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if fits(mid):
            lo = mid
        else:
            hi = mid - 1
    return lo


def fitted(compose: Callable[..., list[str]], most: list[int],
           ceiling: tuple[int, Callable[[str], int]] | None, *, what: str) -> list[str]:
    """`compose(*rooms)`, the rows of a description, within `ceiling`: THE ONE PLACE A BODY GIVES
    WAY to the limit its forge declares (#627, #216). Each composer says which of its parts give
    way, and in which order, by the order of its rooms.

    Each room starts at its `most`. One is taken to nothing before the next is touched, and the
    last one touched is given back the most that fits. Over the limit with every room at nothing,
    `what` is said by name in the log and the adapter's own cut decides the rest."""
    rooms = list(most)
    if ceiling is None:
        return compose(*rooms)
    limit, measure = ceiling

    def fits(tried: list[int]) -> bool:
        return measure("\n".join(compose(*tried))) <= limit

    for i, whole in enumerate(most):
        if fits(rooms):
            return compose(*rooms)
        rooms[i] = 0
        if fits(rooms):
            rooms[i] = longest_that_fits(
                lambda n, i=i: fits([*rooms[:i], n, *rooms[i + 1:]]), whole)
            return compose(*rooms)
    rows = compose(*rooms)
    if not fits(rooms):
        log.warning("BEEVERFORGE_PR_BODY_OVER_LIMIT %s is %d of the %d its forge accepts with "
                    "everything that gives way left out — the forge's own cut decides the rest",
                    what, measure("\n".join(rows)), limit)
    return rows


def display_name(forge: object) -> str:
    """What `forge` calls itself to a reader — `display_name` on its row, or "the forge" (#184).

    ASKED OF THE ROW, because a sentence written in generic code that names a vendor is wrong on
    every other one: the CI-repair brief told the agent "The GitHub CI for this PR is FAILING" on
    Azure Repos, on the local forge and on every add-on. An optional attribute read through `FORGE`,
    like `closing_keyword` and `checks_are_typed`: a row that declares nothing is named neutrally,
    and a test double is not a declaration — only a non-empty string counts."""
    from beeverforge import plugins

    return plugins.display_name(forge, "the forge")


# ---- what a certificate reads off the forge (#356) ---------------------------------------------
#
# `beeverforge certify` asks the forge three questions no job asks: is the branch the platform
# merges into protected, what is the credential a job holds GRANTED, and which releases of the
# platform itself are published. Three OPTIONAL capabilities, for `RepositoryCreatingForge`'s
# reason: the local forge has none of them, an add-on written before them has none, and folding
# them into `ForgeAdapter` would make every double claim answers it cannot give.
#
# EACH IS ASKED THROUGH A MODULE FUNCTION BELOW, never by `isinstance` (a mock satisfies a
# `runtime_checkable` protocol by having attributes), and each has the third answer every read on
# this port has: `None` is "could not read" — no such capability, a credential without the scope
# to ask, a refusal, no network. A certificate turns `None` into `unknown`, and `unknown` is never
# a pass: what nobody read is not certified.


class BranchProtection(BaseModel):
    """What a branch's protection enforces, in four facts a certificate asks about, each
    `True`/`False` when it was read and `None` when it could not be.

    NEUTRAL ON PURPOSE. GitHub spells these as ruleset rules and classic protection fields, Azure
    Repos as branch policies, and each row maps its own vocabulary in. A field the row could not
    read stays `None` rather than `False` — "I could not see the setting" is not "it is off", and
    a certificate that failed a branch over a setting nobody saw would be as wrong as one that
    passed it."""

    model_config = ConfigDict(frozen=True)

    pr_required: bool | None = None
    linear_history: bool | None = None
    force_push_blocked: bool | None = None
    auto_merge_enabled: bool | None = None


@runtime_checkable
class ProtectionReadingForge(Protocol):
    """A forge that can say what protects a branch."""

    def branch_protection(self, repo: str, branch: str) -> BranchProtection | None:
        """What protects `branch` of `repo` ("" = this adapter's own), or None when it could not
        be read at all. A read that saw some settings and not others answers the object, with
        `None` in the fields it could not see."""
        ...


@runtime_checkable
class PermissionReadingForge(Protocol):
    """A forge that can say what the credential it holds is GRANTED."""

    #: The names, in this row's own vocabulary, of the grants that let a credential write the
    #: repository's CI definitions. A LITERAL each row knows about itself, like `Staged`'s
    #: `stage_option`: the core asks whether the read grants meet this set and never spells a
    #: vendor's permission name.
    ci_write_permissions: frozenset[str]

    def credential_permissions(self) -> frozenset[str] | None:
        """Every permission or scope the credential holds, as this vendor names them — or None
        when the vendor does not publish them to the credential, or the read failed."""
        ...


@runtime_checkable
class ReleaseListingForge(Protocol):
    """A forge that can list the published releases of a repository at a URL on its own host."""

    def published_releases(self, url: str) -> list[str] | None:
        """The tags of `url`'s published releases — no draft, no pre-release — or None when `url`
        is not on this forge's host or the list could not be read."""
        ...


def branch_protection_of(forge: object, branch: str, *, repo: str = "") -> BranchProtection | None:
    """What protects `branch` of `repo` on `forge`, or None — the ONE place generic code asks.

    ONLY A REAL ANSWER IS BELIEVED: a `BranchProtection`. A row without the capability, a row
    that raised, and a double answering a mock are all "could not read", and none of them may
    read as a protected branch."""
    ask = FORGE.ask(forge, "branch_protection")
    if not callable(ask) or not (branch or "").strip():
        return None
    try:
        said = ask(repo, branch)
    except Exception as exc:  # noqa: BLE001 — an unreadable protection is not an open branch
        log.info("%s could not read the protection of %s (%s)", type(forge).__name__, branch,
                 str(exc)[:160])
        return None
    return said if isinstance(said, BranchProtection) else None


def unread_checks_of(forge: object, checkout: Path | None) -> str:
    """What `forge`'s credential may not read of the checks of the repository in `checkout`, as
    one sentence with its cost and its remedy, or "" (#963): nothing is missing, it could not be
    told, or the row has nothing to say. The words are the row's."""
    ask = getattr(forge, "unread_checks", None)
    if not callable(ask) or checkout is None:
        return ""
    try:
        said = ask(checkout)
    except Exception as exc:  # noqa: BLE001 — a diagnostic, never the caller's failure
        log.info("%s could not tell which checks it may not read (%s)", type(forge).__name__,
                 str(exc)[:160])
        return ""
    return said if isinstance(said, str) else ""


def credential_permissions_of(forge: object) -> frozenset[str] | None:
    """What the credential `forge` holds is granted, or None — the ONE place generic code asks.

    A set of strings, or nothing: an empty set is a real answer (granted nothing), and a mock or
    a list of anything else is not one."""
    ask = FORGE.ask(forge, "credential_permissions")
    if not callable(ask):
        return None
    try:
        said = ask()
    except Exception as exc:  # noqa: BLE001 — an unreadable grant is not an empty one
        log.info("%s could not read its credential's permissions (%s)", type(forge).__name__,
                 str(exc)[:160])
        return None
    if not isinstance(said, set | frozenset) or not all(isinstance(p, str) for p in said):
        return None
    return frozenset(said)


def ci_write_permissions_of(forge: object) -> frozenset[str]:
    """The grants `forge`'s row says reach its CI definitions — empty when it declares none,
    which a caller reads as "this row cannot say", never as "nothing reaches them"."""
    named = FORGE.ask(forge, "ci_write_permissions")
    if not isinstance(named, set | frozenset) or not all(isinstance(p, str) for p in named):
        return frozenset()
    return frozenset(named)


def published_releases_of(forge: object, url: str) -> list[str] | None:
    """The published release tags of the repository at `url`, read through `forge`, or None —
    the ONE place generic code asks. Only a list of strings is believed."""
    ask = FORGE.ask(forge, "published_releases")
    if not callable(ask) or not (url or "").strip():
        return None
    try:
        said = ask(url)
    except Exception as exc:  # noqa: BLE001 — an unread list is not an empty one
        log.info("%s could not list the releases (%s)", type(forge).__name__, str(exc)[:160])
        return None
    if not isinstance(said, list) or not all(isinstance(t, str) for t in said):
        return None
    return said


# ---- what a project delivered: its merged change requests and its releases (#935) --------------
#
# Read a page at a time by `observability/delivery.py` and published through the sink, so a
# consumer relates a project's delivery to its work without paging through the forge itself. TWO
# OPTIONAL CAPABILITIES, for `RepositoryCreatingForge`'s reason: a forge that keeps no change
# requests or no releases (the local forge keeps neither; Azure Repos keeps no release object)
# does not offer the read, and the publication says that part is NOT AVAILABLE — which is not
# "none" and is not "could not be read".


class ChangeRequest(BaseModel):
    """One merged change request, as a consumer relates it to the work: which one, when it merged,
    and the work item it closed when its text names one. NO TEXT: no title, no description, no
    review — what this is for is counting and relating, never reading.

    `work_item` IS ABSENT, NEVER `""`, when the change request names none: a consumer that grouped
    by an empty reference would chart a work item that does not exist."""

    #: The forge's own number for it, canonical (`#40` → `40`).
    ref: str
    #: When it merged, the provider's own stamp, verbatim.
    merged_at: str
    #: The work item it closed, in the tracker's own spelling (`12`, `PROJ-12`, `acme/api#4`).
    work_item: str | None = None
    #: The provider's own stamp the reader pages by: handed back as `updated_since`, never
    #: published — an update that changed nothing above (a comment) is not a change in delivery.
    updated_at: str = ""

    @field_validator("work_item", mode="before")
    @classmethod
    def _blank_is_absent(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    def published(self) -> dict:
        """What a consumer is given: every field the forge gave, and nothing it did not."""
        return self.model_dump(exclude_none=True, exclude={"updated_at"})


class Release(BaseModel):
    """One release that was CUT — published, not a draft: its reference (the tag), the moment it
    was cut, and its version."""

    ref: str
    cut_at: str
    version: str
    #: See `ChangeRequest.updated_at`.
    updated_at: str = ""

    def published(self) -> dict:
        return self.model_dump(exclude_none=True, exclude={"updated_at"})


class ChangeRequestPage(BaseModel):
    """One page of merged change requests, newest first, and where the next one starts — the
    provider's own cursor (`""` on the last page), which the caller only hands back."""

    items: list[ChangeRequest] = Field(default_factory=list)
    cursor: str = ""


class ReleasePage(BaseModel):
    """One page of cut releases, newest first; see `ChangeRequestPage`.

    `hold` is the stamp of the oldest DRAFT the page met (`""` for none): a draft is not cut yet
    and keeps its creation moment when it is published, so the reader's watermark is held there
    and the next pass reads back to it (`publication.read_pass`)."""

    items: list[Release] = Field(default_factory=list)
    cursor: str = ""
    hold: str = ""


@runtime_checkable
class ChangeRequestsReadable(Protocol):
    """A forge that can read its merged change requests a page at a time.

    A PAGE AT A TIME because the caller spends the forge's rate budget, which the running jobs
    share: a row that reports one has `budget()` (the tracker port's three answers). `None` = COULD
    NOT READ; an empty page = read, and there are none."""

    def merged_change_requests(self, *, updated_since: str = "", cursor: str = "",
                               page_size: int = 50) -> ChangeRequestPage | None:
        """Merged change requests updated at or after `updated_since` (a stamp this provider
        produced, `""` for all), newest-updated first, from `cursor` (`""` for the first page)."""
        ...


@runtime_checkable
class ReleasesReadable(Protocol):
    """A forge that can read its cut releases a page at a time; see `ChangeRequestsReadable`."""

    def cut_releases(self, *, updated_since: str = "", cursor: str = "",
                     page_size: int = 50) -> ReleasePage | None:
        """Releases created at or after `updated_since`, newest first, from `cursor`."""
        ...


#: The factory's own lead line in a change request it opened (`orchestrator/machine.py::
#: card_reference`): `for #12.` where the forge owns the card, `for card PROJ-12 on …` where it does
#: not — and `for card owner/web 3` for a qualified ref, whose `#` the lead writes as a space.
_A_LEAD = re.compile(r"Automated by BeeverForge for (?:#(\d+)\b|card ([^\s#]+?)(?: (\d+))?"
                     r"(?=[\s.,;]|$))")
#: A closing keyword and the item it names, as the forges read one: `Closes #12`, `fixes:
#: owner/repo#12`, `resolves GH-12`.
_A_CLOSING = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+"
                        r"(?:([\w.-]+/[\w.-]+)?#|GH-)(\d+)\b", re.IGNORECASE)
#: The commit trailer the factory writes where the forge does not own the card (`Card: PROJ-12`).
_A_TRAILER = re.compile(r"^Card:\s*(\S+)\s*$", re.MULTILINE)


def closed_work_item(text: str) -> str | None:
    """The work item a change request's description says it closes, or `None` when it names none.

    TRACKER-NEUTRAL: the reference is returned in the tracker's own spelling, whichever names it —
    the factory's lead line first (it names the card on every pairing), then a closing keyword a
    person wrote, then a `Card:` trailer. A bare mention (`see #12`) closes nothing."""
    text = text or ""
    lead = _A_LEAD.search(text)
    if lead:
        if lead.group(1):
            return lead.group(1)
        return f"{lead.group(2)}#{lead.group(3)}" if lead.group(3) else lead.group(2)
    closing = _A_CLOSING.search(text)
    if closing:
        return f"{closing.group(1)}#{closing.group(2)}" if closing.group(1) else closing.group(2)
    trailer = _A_TRAILER.search(text)
    return trailer.group(1) if trailer else None


# ---- a card claimed before it is worked, when deployments share one board (#749) ---------------
#
# Two deployments, each with its own engine namespace, may register one project and its board to
# add capacity. The engine's workflow id stops a second start of a card only inside ONE namespace,
# and the card leaves the pickup column only at the job's first state, by a plain write nobody
# checks a second writer against. So a project that opts in (`Project.shared_board`) has each job
# CLAIM its card first, before it moves or writes anything, in the card's own repository, and a
# claim only one deployment can win is a create that refuses when the name exists.
#
# A ROW CAPABILITY, NOT A PORT METHOD, for `RepositoryCreatingForge`'s reason: a forge with no
# atomic create has nothing honest to answer, and a row that claimed it could would let two
# deployments both win. Such a row reports `claims: unsupported` (`claims_of`), and `doctor` refuses
# `shared_board` on a project that uses it. A claim is released by its holder (`release_card`,
# #750) when its job ends, and by an operator whatever its holder.

#: Where a card's claim lives in its repository: one ref per card, outside `refs/heads` and
#: `refs/tags`, so it is no branch a job pushes and no tag a release or a tag-triggered pipeline
#: reads (`latest_tag` reads the newest tag).
CLAIM_REFS = "refs/beeverforge/claims/"

#: The first line of every claim's message, so a claim reads as one to a person who finds it.
_CLAIM_HEAD = "beeverforge claim"


def claim_key(card: str) -> str:
    """The card's name inside its repository's claim refs: its bare ref (`12`, `CONT-412`), with
    every character but a letter, a digit or `-` written as `_` and its UTF-8 bytes in hex (`a.b`
    is `a_2Eb`, `a_b` is `a_5Fb`). ONE KEY PER CARD: `_` always opens an escape, so two cards never
    share a key, and so never a claim — `a.b` and `a-b` are two cards. The repository is the
    caller's (`claim(..., repo=)`), so a qualified `acme/web#9` is claimed as `9` in `acme/web`."""
    bare = str(card or "").strip().lstrip("#").rsplit("#", 1)[-1].strip()
    if not bare:
        raise ValueError(f"{card!r} names no card, so it has no claim")
    return "".join(ch if (ch.isascii() and ch.isalnum()) or ch == "-"
                   else "".join(f"_{b:02X}" for b in ch.encode()) for ch in bare)


def claim_ref(card: str) -> str:
    """The full ref a card's claim is created at — `refs/beeverforge/claims/<card key>`."""
    return CLAIM_REFS + claim_key(card)


class Holder(BaseModel):
    """Who holds a claim: the deployment's stable id (`runtime/claims.deployment_id`) and the run
    of the job that took it. THE DEPLOYMENT DECIDES OWNERSHIP, never the run: a job that continued
    as new, or was started again by its own deployment, has another run id and still holds it."""

    model_config = ConfigDict(frozen=True)

    deployment: str
    run: str = ""

    def message(self) -> str:
        """The claim's message, as the forge keeps it: the deployment and the run, one per line."""
        return f"{_CLAIM_HEAD}\ndeployment: {self.deployment}\nrun: {self.run}\n"

    @classmethod
    def read(cls, text: str) -> Holder | None:
        """The holder a claim's message names, or None when the text is no claim's message."""
        fields: dict[str, str] = {}
        for line in str(text or "").splitlines():
            name, sep, value = line.partition(":")
            if sep:
                fields.setdefault(name.strip().lower(), value.strip())
        deployment = fields.get("deployment", "")
        return cls(deployment=deployment, run=fields.get("run", "")) if deployment else None

    def __str__(self) -> str:
        return f"{self.deployment} (run {self.run})" if self.run else self.deployment


class _Answer(BaseModel):
    """A claim's answer: who holds it, `Claimed(holder=…)`."""

    model_config = ConfigDict(frozen=True)

    holder: Holder


class Claimed(_Answer):
    """The claim is this deployment's: created now, or already held by it (a resume, a repair of its
    own job, a card it ran before)."""


class HeldBy(_Answer):
    """Another deployment holds the card's claim; this one must not work the card."""


class Released(_Answer):
    """The claim was released: `holder` is who held it until now (#750)."""


class ClaimUnanswered(RuntimeError):
    """The forge did not answer a claim (a 5xx), and reading the claim back found none: NOT A
    REFUSAL, so not `ClaimFailed`. The claim is asked again — the engine retries the job's claim
    activity, and the create is idempotent for its own deployment — rather than failing a job on a
    forge that will answer in a minute."""


class ClaimFailed(RuntimeError):
    """A claim that could not be decided, in one sentence: the forge refused for a reason that is
    not "already exists", answered something that is not a claim, or has no atomic create.

    NEVER A WIN (lesson §2). A job that read a failure as `Claimed` would work a card another
    deployment may be working; one that read it as `HeldBy` would drop a card nobody holds. So it
    is raised, and the job ends on it rather than guessing."""


class ClaimVanished(ClaimFailed):
    """A create refused because the claim existed, and no claim there when it was read: somebody
    released it in between. `runtime/claims.claim` asks once more."""


def settled(existing: Holder | None, me: Holder) -> Claimed | HeldBy:
    """What a row answers once its create was refused because the claim exists: `Claimed` when the
    claim is this deployment's, `HeldBy` when it is another's. `existing` None is a claim released
    between the two (`ClaimVanished`) — an unread one raises in the row's own read. The rows share
    this so no row decides it differently."""
    if existing is None:
        raise ClaimVanished("the card's claim was refused because one was there, and it was gone "
                            "when read — it was released in between")
    if existing.deployment == me.deployment:
        return Claimed(holder=existing)
    return HeldBy(holder=existing)


@runtime_checkable
class ClaimingForge(Protocol):
    """A forge that can claim a card with a create only one caller can win."""

    def claim(self, card: str, holder: Holder, *, repo: str = "") -> Claimed | HeldBy:
        """Create the card's claim in `repo` ("" = this adapter's own) naming `holder`, if absent.
        `Claimed` when it was created now or `holder`'s deployment already held it; `HeldBy` when
        another deployment holds it. RAISES (`ClaimFailed` or the row's own error) on anything
        else — never a win."""
        ...

    def claim_holder(self, card: str, *, repo: str = "") -> Holder | None:
        """Who holds the card's claim, or None when it is not claimed. RAISES when it could not be
        read: an unread claim is not an absent one."""
        ...


def claims_of(forge: object) -> str:
    """`atomic` when `forge`'s row can claim a card (`ClaimingForge`), else `unsupported` — what
    `doctor` says on the project's `shared_board` line. Asked through `FORGE`, like every row
    capability here: a row that declares nothing has no atomic create."""
    able = all(callable(FORGE.ask(forge, name)) for name in ("claim", "claim_holder"))
    return "atomic" if able and not _a_double(forge) else "unsupported"


def _a_double(forge: object) -> bool:
    """A mock answers every attribute, and is not a row that can create anything atomically."""
    return type(forge).__module__.startswith("unittest.mock")


def claim_card(forge: object, card: str, holder: Holder, *, repo: str = "") -> Claimed | HeldBy:
    """Claim `card` through `forge` — the ONE place generic code asks. Raises `ClaimFailed` for a
    row without claims, and for a row that answered anything but `Claimed` or `HeldBy`; the row's
    own errors pass through, so a spent rate limit still reads as itself."""
    if claims_of(forge) != "atomic":
        raise ClaimFailed(f"{display_name(forge)} reports claims: unsupported — it has no create "
                          "only one deployment can win, so turn `shared_board` off for this "
                          "project or work its board from one deployment")
    said = forge.claim(card, holder, repo=repo)  # type: ignore[attr-defined]
    if not isinstance(said, Claimed | HeldBy):
        raise ClaimFailed(f"{display_name(forge)} answered a claim with "
                          f"{type(said).__name__}, which is neither claimed nor held")
    return said


def claim_holder_of(forge: object, card: str, *, repo: str = "") -> Holder | None:
    """Who holds `card`'s claim through `forge`, or None when nobody does. Raises when the row has
    no claims or the read failed: the caller decides what an unread claim means."""
    if claims_of(forge) != "atomic":
        raise ClaimFailed(f"{display_name(forge)} reports claims: unsupported")
    said = forge.claim_holder(card, repo=repo)  # type: ignore[attr-defined]
    if said is not None and not isinstance(said, Holder):
        raise ClaimFailed(f"{display_name(forge)} answered a claim's holder with "
                          f"{type(said).__name__}")
    return said


# ---- a claim released, and the claims a repository holds (#750) --------------------------------
#
# A CLAIM MUST NEVER OUTLIVE ITS WORK SILENTLY: a card whose job ended and kept its claim is
# unpickable for every other deployment sharing the board, and no clock decides ownership here, so
# nothing would ever free it. The job releases its own claim at its one exit; its deployment
# releases at boot the claims it holds with no job running; an operator releases any by hand.
#
# A ROW CAPABILITY beside `ClaimingForge`, asked the same way: a row that can claim and not release
# says `unsupported` here too, by name.


@runtime_checkable
class ReleasingForge(Protocol):
    """A forge that can release a card's claim, and list the claims a repository holds."""

    def unclaim(self, card: str, holder: Holder, *, repo: str = "") -> bool:
        """Remove the card's claim in `repo` IF IT STILL NAMES `holder` (deployment and run).
        True when it was removed, or was already gone; False when it names another holder —
        never removed then. RAISES when the forge refused or did not answer."""
        ...

    def claims_held(self, *, repo: str = "") -> list[tuple[str, Holder]]:
        """Every claim in `repo`: `(claim key, holder)`. RAISES when it could not be read — an
        unread listing is not an empty one."""
        ...


def card_of_key(key: str) -> str:
    """The card a claim key names — `claim_key`'s inverse: every `_XX…` run is the UTF-8 bytes of
    one character, in hex. A key that is no claim key raises `ValueError`."""
    out = bytearray()
    i = 0
    while i < len(key):
        if key[i] == "_":
            out.append(int(key[i + 1:i + 3], 16))
            i += 3
        else:
            out += key[i].encode()
            i += 1
    return out.decode()


def _releases(forge: object) -> bool:
    able = all(callable(FORGE.ask(forge, name)) for name in ("unclaim", "claims_held"))
    return able and claims_of(forge) == "atomic"


def release_card(forge: object, card: str, me: Holder | None, *,
                 repo: str = "") -> Released | HeldBy | None:
    """Release `card`'s claim through `forge` — the ONE place generic code asks (#750).

    `me` is who asks. ONLY ITS OWN, EXACTLY: the claim is released when it names `me`'s deployment
    AND `me`'s run — so a job releases the claim it took, and a worker releasing a job that is gone
    (a stop, its boot, a closed card) names the run it means. A release that names no run frees no
    claim that names one: "any run of this deployment" would free the claim a live job of it took
    a moment ago, and two deployments would then work the card. `me=None` is AN OPERATOR, whatever
    the holder; only the audited `claim_release` passes it. Answers `Released(previous holder)`,
    `HeldBy(the holder)` when the claim is not `me`'s (nothing is touched), or None when the card
    has no claim. Raises `ClaimFailed` for a row that cannot release, and when the claim moved
    between the read and the delete — the row's delete is conditional on the claim it read."""
    if not _releases(forge):
        raise ClaimFailed(f"{display_name(forge)} reports claims: unsupported — it cannot release "
                          f"a claim, so release it on the forge by hand")
    existing = claim_holder_of(forge, card, repo=repo)
    if existing is None:
        return None
    if me is not None and (existing.deployment != me.deployment or existing.run != me.run):
        return HeldBy(holder=existing)
    if not forge.unclaim(card, existing, repo=repo):  # type: ignore[attr-defined]
        raise ClaimFailed(f"the claim of {card} changed while it was released — it was "
                          f"{existing} and is no longer; read it again before releasing it")
    return Released(holder=existing)


def claims_held(forge: object, *, repo: str = "") -> list[tuple[str, Holder]]:
    """Every claim `forge` holds in `repo`: `(card, holder)`, the card read back from its key.
    Raises for a row without claims, and when the listing could not be read."""
    if not _releases(forge):
        raise ClaimFailed(f"{display_name(forge)} reports claims: unsupported")
    said = forge.claims_held(repo=repo)  # type: ignore[attr-defined]
    return [(card_of_key(key), holder) for key, holder in said]


# ── a merged change and the later deploys that may carry it (T3) ───────────────────────────────

@runtime_checkable
class DeployHistoryForge(Protocol):
    """A forge that can say which runs of a deploy pipeline happened on a branch, whether a run's
    commit contains a change merged before it, and why a failed run failed.

    WHY IT EXISTS: a merged card whose own deploy failed stayed undelivered for days although a
    later run of the same pipeline went green with the change in it. Whether that run carries the
    change is ANCESTRY — the merge commit is the run's commit or one of its ancestors — which the
    forge answers and a person should never be asked to check."""

    def deploy_runs(self, *, workflow: str, branch: str, limit: int = 20) -> list[dict] | None:
        """The latest runs of the deploy `workflow` on `branch`, newest first, each
        `{"id", "sha", "status", "url", "at"}` with `status` one of `success`, `failure`,
        `pending` — or None when the forge could not be asked."""
        ...

    def contains(self, *, sha: str, commit: str) -> bool | None:
        """Whether `sha` is `commit` or one of its ancestors — whether a run on `commit` built the
        change merged as `sha`. None when the forge could not tell."""
        ...

    def deploy_failure(self, *, run: str) -> dict | None:
        """Why the run `run` (its id) failed: `{"stage", "url", "excerpt"}` — the failing stage or
        job by its name, where a person reads it, and the end of its log — or None when the forge
        could not say."""
        ...


@runtime_checkable
class RunsAgainForge(Protocol):
    """A forge that can say what ran on a branch, whichever pipeline it was, and run a failed run
    again: what a Tech Lead needs of a deploy that failed for a reason that passes, and to see that
    the main line is red (`runs_on_of`, `run_again_of`)."""

    def runs_on(self, *, branch: str, limit: int = 40) -> list[dict] | None:
        """The latest runs of every pipeline on `branch` that a change or a person started, newest
        first, each as `DeployHistoryForge.deploy_runs` says one, with `name` its pipeline's. A run
        on a timer is none of them: it says nothing about the change before it."""
        ...

    def run_again(self, *, run: str) -> None:
        """Run the failed jobs of `run` again, the same run on the same commit. RAISES, in the
        forge's words, when it does not."""
        ...


@runtime_checkable
class RunContentsForge(Protocol):
    """A forge that can say WHAT A RUN OF ITS PIPELINE PUBLISHED — its artefacts, and the names of
    the files in one.

    WHY IT EXISTS: a green run was read as having published what a card's criterion claims it
    publishes, and a run can be green and have left nothing. ARTEFACTS, and not package versions:
    neither hosted forge says which run published a version of a package, so one cannot be asked
    of a run. An optional capability: a row without it cannot be asked (`lists_a_run`)."""

    def run_artefacts(self, *, run: str) -> list[dict]:
        """Every artefact the run `run` (its id) published, each `{"name", …}` with whatever the
        row needs to open it. `[]` is a run that published none. RAISES when the forge could not be
        asked; a listing it did not read whole ends with one whose `name` is `""`."""
        ...

    def artefact_files(self, *, run: str, artefact: dict, timeout: float) -> list[str] | None:
        """The paths of the files in `artefact` (one of `run_artefacts`), read within `timeout`
        seconds, nothing written anywhere — None when they cannot be listed (an artefact too large
        to open, a kind this row cannot look inside)."""
        ...


def lists_a_run(forge: object) -> bool:
    """Whether `forge` can be asked what a run published (`RunContentsForge`)."""
    return callable(FORGE.ask(forge, "run_artefacts")) and callable(
        FORGE.ask(forge, "artefact_files"))


#: How a test came out, in every row's words.
TEST_RESULTS = ("passed", "failed", "skipped")


@runtime_checkable
class TestResultsForge(Protocol):
    """A forge that can say WHAT ONE RUN OF ITS PIPELINE WAS and how each test it published came
    out (`runtime/test_evidence.py`).

    WHY IT EXISTS: a person asked for the record of a passing run of a card's tests — the run, its
    commit, its date, the tests by name — and the platform could say only that a check was green.
    An optional capability: a row without it is one whose runs nobody can read here."""

    __test__ = False       # a port, not a test class

    def test_run(self, *, run: str, timeout: float) -> dict | None:
        """The run `run` (its id): `{"id", "name", "url", "sha", "branch", "at", "status", "tests"}`
        — `name` what `dispatch_workflow` takes, `status` one of `success`, `failure` and
        `pending`, `tests` one `{"name", "result"}` per test it published (`TEST_RESULTS`).
        `tests` `[]` is a run that published none; None, results that could not be read — never the
        one for the other. RAISES when the run itself could not be read."""
        ...


def test_run_of(forge: object, *, run: str, timeout: float) -> dict | None:
    """`forge.test_run`, asked the way every optional capability is — None for a row that has no
    such read, one that did not answer, or an answer that is no run."""
    ask = FORGE.ask(forge, "test_run")
    if not callable(ask) or not run:
        return None
    try:
        found = ask(run=run, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 — an unread run is said as unread by the caller
        log.info("%s could not read the run %s (%s)", type(forge).__name__, run, str(exc)[:160])
        return None
    return dict(found) if isinstance(found, dict) else None


test_run_of.__test__ = False


def deploy_runs_of(forge: object, *, workflow: str, branch: str,
                   limit: int = 20) -> list[dict] | None:
    """`forge.deploy_runs`, asked the way every optional capability is — None for a row that has
    no such listing, a read that failed, or an answer that is not a list: none of them is "no run
    happened"."""
    ask = FORGE.ask(forge, "deploy_runs")
    if not callable(ask) or not workflow or not branch:
        return None
    try:
        found = ask(workflow=workflow, branch=branch, limit=limit)
    except Exception as exc:  # noqa: BLE001 — an unread list is not an empty one
        log.info("%s could not list the runs of %s on %s (%s)", type(forge).__name__, workflow,
                 branch, str(exc)[:160])
        return None
    return [dict(r) for r in found if isinstance(r, dict)] if isinstance(found, list) else None


def runs_on_of(forge: object, *, branch: str, limit: int = 40) -> list[dict] | None:
    """`forge.runs_on`, asked as `deploy_runs_of` asks: None for a row that cannot say and for a
    read that failed, and neither is "nothing ran"."""
    ask = FORGE.ask(forge, "runs_on")
    if not callable(ask) or not branch:
        return None
    try:
        found = ask(branch=branch, limit=limit)
    except Exception as exc:  # noqa: BLE001 — an unread list is not an empty one
        log.info("%s could not list the runs on %s (%s)", type(forge).__name__, branch,
                 str(exc)[:160])
        return None
    return [dict(r) for r in found if isinstance(r, dict)] if isinstance(found, list) else None


def run_again_of(forge: object, *, run: str) -> str | None:
    """`forge.run_again`: "" when the forge took it, why it did not in its words, and None for a row
    that cannot run anything again. A forge that raised did NOT take it, and is never read as if it
    had: whoever waits for the run would wait for nothing."""
    ask = FORGE.ask(forge, "run_again")
    if not callable(ask) or not str(run or "").strip():
        return None
    try:
        ask(run=str(run))
    except Exception as exc:  # noqa: BLE001 — a refusal, in the forge's words
        log.info("%s did not run %s again (%s)", type(forge).__name__, run, str(exc)[:300])
        return str(exc)[:300] or "the forge did not say why"
    return ""


def contains_of(forge: object, *, sha: str, commit: str) -> bool | None:
    """`forge.contains` — None for a row that cannot tell, a read that failed or an answer that is
    not a yes or a no. Only `True` delivers a card."""
    if sha and sha == commit:
        return True
    ask = FORGE.ask(forge, "contains")
    if not callable(ask) or not sha or not commit:
        return None
    try:
        said = ask(sha=sha, commit=commit)
    except Exception as exc:  # noqa: BLE001 — "could not tell" is not "no"
        log.info("%s could not tell whether %s contains %s (%s)", type(forge).__name__,
                 commit[:12], sha[:12], str(exc)[:160])
        return None
    return said if isinstance(said, bool) else None


def stage_path(path: object) -> str:
    """A failed run's place as `A / B / C`, each segment ONCE: a pipeline names its stage, its
    phase and its job alike, so the path built from a record's parents repeated the same name
    ("Build / Build / Roll"). The first of a repeated segment stays, the order is kept."""
    seen: list[str] = []
    for part in str(path or "").split(" / "):
        part = part.strip()
        if part and part not in seen:
            seen.append(part)
    return " / ".join(seen)


def deploy_failure_of(forge: object, *, run: str) -> dict | None:
    """`forge.deploy_failure` — None when the row cannot say or the read failed."""
    ask = FORGE.ask(forge, "deploy_failure")
    if not callable(ask) or not str(run or "").strip():
        return None
    try:
        said = ask(run=str(run))
    except Exception as exc:  # noqa: BLE001 — the failure stands without its excerpt
        log.info("%s could not say why run %s failed (%s)", type(forge).__name__, run,
                 str(exc)[:160])
        return None
    if not isinstance(said, dict):
        return None
    # THE RAW LOG TAIL: the telling lines are chosen from it by the runtime
    # (`runtime/failure_evidence.read_deploy_failure`), which the Core may not import
    return {"stage": stage_path(said.get("stage")), "url": str(said.get("url") or ""),
            "excerpt": str(said.get("excerpt") or "")[-RAW_LOG_CHARS:]}


#: How much of a failed run's log an adapter's answer carries, for the telling lines to be chosen
#: among.
RAW_LOG_CHARS = 60000
#: How much of a failed run's log travels to the operators and onto the card's record.
EXCERPT_CHARS = 1500
#: How many of the last lines of a failed run's log an adapter hands over, for the telling lines
#: to be chosen among (`failure_evidence.telling_lines`).
LOG_LINES_READ = 600


def run_id_of(url: str) -> str:
    """A pipeline run's id from where a person reads it — `…/actions/runs/<id>` on this
    deployment's GitHub, `…?buildId=<id>` on Azure Pipelines — or `""` when the address names
    none, or is on another host, whose numbers name other runs here."""
    import re
    import urllib.parse

    from beeverforge.adapters import github_host

    found = re.search(r"(?:^|/)actions/runs/(\d+)", github_host.path_here(url or ""))
    if not found:
        try:
            host = urllib.parse.urlsplit(url or "").hostname or ""
        except ValueError:
            return ""
        if host == "dev.azure.com" or host.endswith(".visualstudio.com"):
            found = re.search(r"[?&]buildId=(\d+)", url)
    return found.group(1) if found else ""


# ── what a change delivered, and where a person reads it (2026-12-13) ──────────────────────────

#: What a change did to a file: put it there (a rename's new name included), edited it, or took it
#: away (a rename's old name included).
ADDED, CHANGED, REMOVED = "added", "changed", "removed"


class ChangedFile(BaseModel):
    """One file a change touched, by its path in the repository, and how (`ADDED`, `CHANGED`,
    `REMOVED`)."""

    model_config = ConfigDict(frozen=True)

    path: str
    how: str


@runtime_checkable
class ChangedFilesForge(Protocol):
    """A forge that can say which files a change touched, and where a person reads one of them as it
    was at a commit.

    WHY IT EXISTS: the announcement of a delivered document listed every path its CARD names, a
    model to follow included, each linked to the pull request. What was delivered is the change's
    to say, and it is read at its file."""

    def changed_files(self, *, pr: str) -> list[ChangedFile] | None:
        """Every file the pull request touched — or None when the forge could not say all of
        them: a list known to be partial is not an answer."""
        ...

    def file_link(self, *, path: str, commit: str, pr: str) -> str:
        """The page where a person reads `path` as it is at `commit`, in the repository `pr` was
        merged in — a project may have several — or "" when this forge has none."""
        ...


def changed_files_of(forge: object, *, pr: str) -> list[ChangedFile] | None:
    """`forge.changed_files`, asked the way every optional capability is — None for a row that
    cannot say, a read that failed or an answer that is no list of files: none of them is "it
    changed nothing"."""
    ask = FORGE.ask(forge, "changed_files")
    if not callable(ask) or not str(pr or "").strip():
        return None
    try:
        found = ask(pr=pr)
    except Exception as exc:  # noqa: BLE001 — an unread change is not an empty one
        log.info("%s could not say which files %s touched (%s)", type(forge).__name__, pr,
                 str(exc)[:160])
        return None
    if not isinstance(found, list) or not all(isinstance(f, ChangedFile) for f in found):
        return None
    return found


class CommitHand(BaseModel):
    """Who made one commit on a pull request, oldest-to-newest order, as TWO different sources say
    it (#1303, F2).

    MATCHED is the forge's OWN account for it, "" when it could not name one. An account cannot be
    put a name to that is not one's own the way the fields below can.

    RAW is what git itself records on the commit (`commit.author`/`commit.committer`): a name and
    an email ANYBODY WITH PUSH ACCESS SETS WITH `git config user.name`/`user.email` BEFORE THEY
    COMMIT. It costs nothing and proves nothing — read only when the matched account above could
    not say, because nothing else is left to ask."""

    model_config = ConfigDict(frozen=True)

    sha: str
    author_login: str = ""
    committer_login: str = ""
    author_name: str = ""
    author_email: str = ""
    committer_name: str = ""
    committer_email: str = ""


def commits_of(forge: object, *, pr: str) -> list[CommitHand] | None:
    """Every commit on `pr`, oldest first, each as `CommitHand` says it (`forge.commits`) — None
    for a row with no such read, or one that failed: an unread history is not "nothing was
    pushed"."""
    ask = FORGE.ask(forge, "commits")
    if not callable(ask) or not str(pr or "").strip():
        return None
    try:
        found = ask(pr=pr)
    except Exception as exc:  # noqa: BLE001 — unread commits are not "none were made"
        log.info("%s could not list the commits of %s (%s)", type(forge).__name__, pr,
                 str(exc)[:160])
        return None
    if not isinstance(found, list) or not all(isinstance(c, CommitHand) for c in found):
        return None
    return found


def whoami_of(forge: object) -> str | None:
    """`forge.whoami`, asked the way every optional capability is (#1303, F2): the identity this
    credential pushes as, read from the forge itself — never a name written in config — so that a
    commit's pusher can be compared against it directly. None for a row with no such read, or one
    that failed."""
    ask = FORGE.ask(forge, "whoami")
    if not callable(ask):
        return None
    try:
        found = ask()
    except Exception as exc:  # noqa: BLE001 — an unread identity is not "none pushes this way"
        log.info("%s could not say which identity it pushes as (%s)", type(forge).__name__,
                 str(exc)[:160])
        return None
    return found if isinstance(found, str) and found else None


@dataclass(frozen=True)
class ChangeRefs:
    """Where a change stands on the forge: the branch it is on, the branch it goes into, and the
    commit its head is at RIGHT NOW. All three are read together, so the head belongs to the
    branch."""

    branch: str
    base: str
    head: str


def change_refs_of(forge: object, *, pr: str) -> ChangeRefs | None:
    """`forge.change_refs`, asked the way every optional capability is: None for a row that cannot
    say, a read that failed, or an answer with no commit in it. A tool that merges or pushes a
    change pins the head it read, so "unknown" must never read as "unchanged"."""
    ask = FORGE.ask(forge, "change_refs")
    if not callable(ask) or not str(pr or "").strip():
        return None
    try:
        found = ask(pr=pr)
    except Exception as exc:  # noqa: BLE001 — an unread head is not a head that did not move
        log.info("%s could not say where %s stands (%s)", type(forge).__name__, pr,
                 str(exc)[:160])
        return None
    if not isinstance(found, ChangeRefs) or not (found.branch and found.base and found.head):
        return None
    return found


def tags_at(forge: object, *, sha: str) -> list[str]:
    """The tags of the commit `sha`, through an optional `forge.tags_at(sha=…)` — `[]` for a row
    that has no such read, one that did not answer, and a commit with none: whoever asks is told of
    a tag that is there, and of nothing else."""
    ask = FORGE.ask(forge, "tags_at")
    if not callable(ask) or not str(sha or "").strip():
        return []
    try:
        found = ask(sha=sha)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.info("%s could not say which tags %s carries (%s)", type(forge).__name__, sha[:12],
                 str(exc)[:160])
        return []
    return [str(t) for t in found if t] if isinstance(found, list) else []


def repository_of_change(forge: object, pr: str) -> str:
    """The repository the pull request `pr` is in, as this forge's refs write one — read off what
    the platform holds about it (its address, the row that opened it), with no call. `""` when the
    row cannot say: the caller then reads the project's own, as before anybody asked."""
    ask = FORGE.ask(forge, "repository_of_pr")
    if not callable(ask) or not str(pr or "").strip():
        return ""
    try:
        found = ask(pr)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.info("%s could not say which repository %s is in (%s)", type(forge).__name__, pr,
                 str(exc)[:160])
        return ""
    return found if isinstance(found, str) else ""


@dataclass(frozen=True)
class Arming:
    """Whether the forge will merge a pull request BY ITSELF once its checks pass, and who asked it
    to. Read from the forge each time it is needed, never remembered: a job can hold a pull
    request as a person's while the forge still carries an arming an earlier attempt set."""

    armed: bool
    #: armed by the identity this adapter acts as: the only arming the platform may withdraw
    ours: bool = False
    #: who armed it, as a person reads the name; "" when nobody did or the forge names nobody
    by: str = ""
    #: the pull request is still open. A merged or closed one takes no push.
    is_open: bool = True


def arming_of(forge: object, pr: str) -> Arming | None:
    """`forge.auto_merge_armed`, asked the way every optional capability is: None for a row that
    cannot say and for a read that failed. NONE IS NOT "NOT ARMED": the one caller pushes an
    agent's work to the pull request, and an arming it did not see would merge that work unread."""
    ask = FORGE.ask(forge, "auto_merge_armed")
    if not callable(ask) or not str(pr or "").strip():
        return None
    try:
        found = ask(pr=pr)
    except Exception as exc:  # noqa: BLE001 — unread, said as unread: the caller pushes nothing
        log.warning("BEEVERFORGE_ARMING_UNREAD %s could not say whether a merge is armed on %s "
                    "(%s)", type(forge).__name__, pr, str(exc)[:160])
        return None
    return found if isinstance(found, Arming) else None


class MergeInTheWay(RuntimeError):
    """Why nothing may be pushed to a pull request now, in a sentence a card can carry. WHAT TO DO
    NEXT IS NOT IN IT: a job that held on it is resumed, and a change somebody asked for at an open
    gate is asked for again."""


class SomebodyElsesMerge(MergeInTheWay):
    """The merge in the way is one somebody else set: theirs to withdraw, and no try of ours
    changes it."""


def withdraw_before_a_push(forge: object, pr: str) -> bool:
    """THE DOOR EVERY PUSH OF AN AGENT'S WORK TO AN OPEN PULL REQUEST GOES THROUGH. True when a
    merge the platform armed was withdrawn, False when none was armed; `MergeInTheWay` when
    nothing may be pushed.

    AN ARMED MERGE TAKES WHATEVER THE BRANCH HOLDS WHEN ITS CHECKS PASS. A repair pushed to one was
    merged with nobody having read it, which happened on a deployment more than once. So the arming
    is withdrawn FIRST, and the pull request is read again: only one that reads unarmed and open is
    pushed to. Nothing arms it again: the merge is a person's from there.

    AN ARMING SOMEBODY ELSE SET IS NEITHER WITHDRAWN NOR PUSHED INTO. Withdrawing it overrides a
    person on their own forge; pushing into it merges code nobody read under their name. The
    sentence names them, and the pass waits for them.

    COULD NOT READ IS NOT "NOT ARMED", before the withdrawal and after it."""
    was = arming_of(forge, pr)
    if was is None:
        raise MergeInTheWay(
            f"the forge did not say whether a merge is armed on {pr}, so nothing was pushed to it: "
            f"an armed merge would take what this pass wrote before anybody read it.")
    if not was.is_open:
        raise MergeInTheWay(f"{pr} is not open any more (it was merged or closed while this pass "
                            f"ran), so nothing was pushed to it.")
    if not was.armed:
        return False
    if not was.ours:
        raise SomebodyElsesMerge(
            f"{was.by or 'an account that is not this platform'} set {pr} to merge by itself once "
            f"its checks pass, so nothing was pushed to it: what this pass wrote would go in under "
            f"their name before anybody read it. That waits until they withdraw it, or merge the "
            f"pull request themselves.")
    try:
        forge.disable_auto_merge(pr=pr)  # type: ignore[attr-defined] — on the port
    except Exception as exc:  # noqa: BLE001 — said on the card, and nothing is pushed
        log.warning("BEEVERFORGE_ARMING_NOT_WITHDRAWN %s on %s (%s)", type(forge).__name__, pr,
                    str(exc)[:160])
        raise MergeInTheWay(
            f"the merge this platform armed on {pr} could not be withdrawn ({str(exc)[:200]}), so "
            f"nothing was pushed to it.") from exc
    now = arming_of(forge, pr)
    if now is None or now.armed:
        raise MergeInTheWay(
            f"the merge this platform armed on {pr} was asked to be withdrawn and the forge "
            f"{'still shows it armed' if now is not None else 'could not be read afterwards'}, so "
            f"nothing was pushed to it.")
    if not now.is_open:
        raise MergeInTheWay(f"{pr} merged or closed while its armed merge was being withdrawn, "
                            f"so nothing was pushed to it.")
    return True


def disable_auto_merge_unless_anothers(forge: object, pr: str) -> str:
    """`forge.disable_auto_merge`, after a guard refused what a pull request holds, as it always
    was: also when nothing is armed, and WHEN NOBODY COULD SAY WHO ARMED IT, because a merge left
    armed on code a guard refused is the dear direction. Only an arming positively read as somebody
    ELSE'S is left: it is theirs, on their own forge. Answers the words that name them, for what the
    card says of it, and "" otherwise."""
    was = arming_of(forge, pr)
    if was is not None and was.armed and not was.ours:
        return (f". {was.by or 'An account that is not this platform'} set it to merge by itself "
                f"once its checks pass, and that stands: it is theirs to withdraw")
    forge.disable_auto_merge(pr=pr)  # type: ignore[attr-defined] — on the port
    return ""


def file_link_of(forge: object, *, path: str, commit: str, pr: str) -> str:
    """`forge.file_link` — "" for a row that has no such page, a read that failed, or no commit to
    read it at: a link to another version of the file is not its link."""
    ask = FORGE.ask(forge, "file_link")
    if not callable(ask) or not path or not commit:
        return ""
    try:
        return str(ask(path=path, commit=commit, pr=pr) or "")
    except Exception as exc:  # noqa: BLE001 — the file is named without its link
        log.info("%s has no page for %s at %s (%s)", type(forge).__name__, path, commit[:12],
                 str(exc)[:160])
        return ""
