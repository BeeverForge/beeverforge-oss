"""Propose a project's manifest as a PULL REQUEST — the onboarding step, done server-side.

THE GAP THIS CLOSES, raised by the pilot operator on the day it mattered: *"how could this have
the option of running 100% in the cloud if there is a dependency on my
laptop?"* (2026-08-12). The
factory's own work never needed a personal machine — it clones, builds, tests, branches, opens
the pull request, watches the deploy, all where the stack runs. The exception was AUTHORING
`.beeverforge/project.yaml`: `env apply` wrote a file into a checkout, so a project registered by
clone URL was refused, and somebody had to have the repository on a machine somewhere.

Writing it into the worker's own cache clone would be worse than the refusal: nobody reviews
that tree and the next fetch replaces it. The manifest belongs in the client's repository, in a
diff a human reads — which is exactly what a pull request is. The product module already
proposes requirements this way (`product/authoring.py`); this is the same shape for the
engineering half, and it deliberately reuses that module's hard-won arms:

    the idempotency question goes through the PORT (`pr_for_head`), because a `gh` lookup
    answers "" both for "never proposed" and for "could not reach the repository", and a caller
    writing `if not found: propose()` files the duplicate on the transient failure;

    a branch pushed with no pull request on it — the window a rate limit or a dying worker
    lands in — is FINISHED rather than re-pushed, because a second attempt's `push -u` is
    rejected as non-fast-forward and the verb wedges permanently;

    the commit carries the bot identity explicitly (`-c user.name=…`), because a clean
    container has no ambient git identity and git refuses the commit with "Please tell me who
    you are" — which is what a fresh deployment is.

NOT MERGED, and that is the point rather than a limitation: the manifest declares what the
factory will run against this repository, and a human reading it before it is true is the whole
reason it lives in the repository at all.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from beeverforge import gitcredential, gitowner, gitpin

log = logging.getLogger("beeverforge.onboarding.propose_manifest")

_GIT_TIMEOUT = 180

#: Deterministic, so a retry finds its own pull request instead of opening a second one.
BRANCH = "beeverforge/manifest"


@dataclass(frozen=True)
class Proposal:
    """What happened, in the terms a caller has to report."""

    ok: bool
    #: the pull request's URL when there is one
    url: str = ""
    #: the branch the proposal lives on, whatever else happened
    ref: str = ""
    #: True when this found work already proposed and did not propose it again
    existed: bool = False
    #: one sentence for a person — the failure, or what was done
    detail: str = ""
    #: the temporary clone, when the caller still needs to read from it
    checkout: Path | None = None


def _git(args: list[str], cwd: Path | None = None,
         env: dict[str, str] | None = None) -> tuple[int, str]:
    """One git call, authored as the bot — the identity carried, never assumed. One that reaches a
    URL carrying the platform's credential (a clone, a probe, a push) asks no credential helper
    (#744).

    A TIMEOUT IS AN ORDINARY OUTCOME HERE, AND ITS EXCEPTION CARRIES THE ARGV. `subprocess.run`
    raises `TimeoutExpired` whose `str()` includes the whole command — and one of these commands
    is `git clone https://beeverforge:<token>@…`. Unguarded it would travel up as a traceback
    through the CLI, into a refusal string and into whatever log reads it: a live credential
    published by a slow network. Caught here, scrubbed, and returned as an ordinary failure the
    caller already knows how to report (pre-commit adversarial review, 2026-08-12)."""
    from beeverforge.credentials import bot_identity

    bot = bot_identity()
    ident = ["-c", f"user.name={bot.name}", "-c", f"user.email={bot.email}"]
    try:
        # A REPOSITORY A PERSON OWNS IS SERVED BY ITS OWNER (#893), a push as a clone
        with gitowner.serving(args) as served:
            command, env = gitcredential.signed(["git", *ident, *served], env)
            p = subprocess.run(command, cwd=cwd, capture_output=True, text=True,
                               timeout=_GIT_TIMEOUT, check=False, env=env)
    except gitowner.Refused as exc:
        return 128, _Refused(scrub(str(exc)))
    except subprocess.TimeoutExpired:
        return _timed_out(args)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _timed_out(args: list[str]) -> tuple[int, str]:
    return 124, (f"git {gitpin.subcommand(args) or '?'} timed out after {_GIT_TIMEOUT}s — the "
                 f"repository may be large or the network slow; nothing was changed")


def _in_the_checkout(args: list[str], checkout: Path) -> tuple[int, str]:
    """A git call in a checkout the box may have written in (#400). The proof before a proposal runs
    the repository's own commands; on the worktree box they run in a linked worktree of this
    checkout, whose git configuration and hooks are then theirs. So: no hooks, and the environment
    those commands had."""
    from beeverforge.adapters.sandbox.worktree import _scrubbed_env

    return _git([*gitpin.HOOKLESS, *args], cwd=checkout, env=_scrubbed_env())


def _push(checkout: Path, branch: str, clone_url: str) -> tuple[int, str]:
    """`branch` of `checkout`, forced onto `clone_url`, FROM A REPOSITORY OF THE HOST'S OWN, as a
    job's push is (`host_push`, #386): run in the checkout, the push read whatever configuration
    the proof's commands had left there, with the credential in hand (#400)."""
    from beeverforge.adapters.sandbox.host_push import push_from_the_hosts_own_repository
    from beeverforge.adapters.sandbox.worktree import _scrubbed_env

    git_dir = checkout / ".git"
    if git_dir.is_symlink() or not git_dir.is_dir():
        return 1, f"{git_dir} is no longer the directory the clone made, so nothing was pushed"

    def run(argv: list[str], *, timeout: float = _GIT_TIMEOUT,
            env: Mapping[str, str] | None = None) -> tuple[int, str]:
        try:
            p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False,
                               env={**(env or os.environ), "GIT_TERMINAL_PROMPT": "0"})
        except subprocess.TimeoutExpired:
            return _timed_out(argv)
        return p.returncode, (p.stdout or "") + (p.stderr or "")

    try:
        push_from_the_hosts_own_repository(
            git_dir=git_dir, branch=branch, target=clone_url, run=run, redact=scrub,
            ambient_env=None if gitcredential.carries_credential(clone_url) else _scrubbed_env())
    except RuntimeError as exc:
        if isinstance(exc.__cause__, gitowner.Refused):
            return 128, _Refused(scrub(str(exc.__cause__)))
        return 1, scrub(str(exc))
    return 0, ""


def scrub(text: str) -> str:
    """A token inside an authenticated remote URL never reaches a log or a message."""
    return re.sub(r"(https://)[^@/\s]+@", r"\1***@", text or "")


class _Refused(str):
    """What `_git` answers for a repository git refused its owner (#893): the cause and the remedy
    as `gitowner` words them, which `tail` keeps whole."""


def tail(out: str, most: int = 200) -> str:
    """What a person reads of a failed git call: its last `most` characters, scrubbed, and a
    refusal's cause and remedy whole, because the cause is what a cut from the front takes
    first."""
    return scrub(out) if isinstance(out, _Refused) else scrub(out)[-most:]


def leaves_the_repository(path: str) -> bool:
    """Whether `path` names a file no pull request on the repository could carry.

    GitHub issue #259.

    ABSOLUTE-WINS, DECIDED BEFORE THE WRITE. Both PR paths composed their destination as
    `checkout / manifest_path`, and `pathlib` lets an absolute right-hand operand win — so a
    project whose registry row reads `manifest_path: /srv/beeverforge/manifests/<p>.yaml` had the
    clone prefix silently dropped: the manifest was written over that REAL file outside the
    throwaway clone (rotating the previous one to `.bak`), and only then did `git add` refuse it
    — `'…' is outside repository at '/tmp/beeverforge-…'`, exit 128, git's words for a path the
    platform composed. A refusal that arrives after the write is worth nothing, which is why the
    two verbs ask this before they write anything and before they clone.

    ASKED OF THE VALUE, not of a directory on disk: the registry row alone decides it, so the
    answer is the same for every repository and exists before any clone does. `..` counts —
    climbing out of the root leaves the repository as surely as starting outside it — and `.`
    does not, `PurePosixPath` having dropped it already. Backslashes are folded to `/` so a
    Windows-shaped row is read as the separators it means rather than as one long filename, and
    a DRIVE (`C:/…`, `C:…`) is one of those things it means — see the comment on that line.

    THIS IS THE ONE PLACE AN EXPLICIT `manifest_path` IS REFUSED RATHER THAN OBEYED, and
    `beeverforge/namespace.py` writes that rule down: reading honours a manifest outside the
    repository through the very same join — setup, the gates, `box prove` and `doctor` all work
    against one — but a pull request carries only what lives in the repository it is opened on.
    """
    text = str(path).replace("\\", "/")
    # A WINDOWS DRIVE IS ABSOLUTE AND `PurePosixPath` DOES NOT KNOW IT (review, 2026-09-21).
    # `C:/srv/p.yaml` is an ordinary RELATIVE path to posix, so it answered "inside" — and the
    # reviewer checked the consequence before calling it anything: the join lands in the clone, so
    # the defect above does not recur and no client's file is written over. What it would do is
    # commit a directory literally named `C:`, which is not the row anybody wrote. `C:p.yaml`, the
    # drive-RELATIVE shape, is the same answer for the same reason. Matched on the value, like
    # everything else here, rather than by asking `PureWindowsPath`: that call reads `/srv` — the
    # shape this was built for — as NOT absolute, having no drive.
    if re.match(r"^[A-Za-z]:", text):
        return True
    relative = PurePosixPath(text)
    if relative.is_absolute():
        return True
    depth = 0
    for part in relative.parts:
        depth += -1 if part == ".." else 1
        if depth < 0:
            return True
    return False


def default_branch(checkout: Path) -> str:
    """What the clone actually landed on — the repository's own default branch.

    ASKED, NEVER ASSUMED. The caller's `base` comes from `load_manifest_base_branch`, which
    answers `main` unless the registry names something else — so a client on `master` or
    `develop` got a pull request against a branch that does not exist, after the push had
    already happened (pre-commit review, 2026-08-12).

    ONE HOME FOR THE GIT QUESTION (#162). The reading lives in `repo_cache.current_branch`, which
    answers `""` for an absent tree, a corrupt one and a detached HEAD; this adds the fallback ITS
    caller needs — a manifest proposal has to name a branch, and `main` is the framework's word
    for "no idea". The cache needs the opposite, so the fallback belongs at the caller and the
    reading belongs in one place. Two copies of this drifted apart once already."""
    from beeverforge.runtime.repo_cache import current_branch

    return current_branch(checkout) or "main"


def clone_for_proposal(*, clone_url: str, base: str = "",
                       history: bool = False) -> tuple[Path | None, str]:
    """A shallow checkout to read from and write into, or `(None, why)`.

    `base` empty clones the repository's OWN default branch, which is what a caller that does
    not know it should ask for — pinning `main` is how a `master` repository fails at the pull
    request, one step after the push.

    `history=True` asks for a checkout whose LOG can be read (`onboarding/history.py`). `--depth 1`
    carries exactly one commit, so every question about churn, authorship or age answers "1,
    everywhere" — and a caller that read that as an answer would rank every area of the repository
    identically. It clones `--filter=blob:none` rather than simply dropping the depth limit: that
    fetches the whole commit graph and the trees `--name-only` needs, while leaving every
    HISTORICAL file's content on the server, which on a fifteen-year monolith is the difference
    between seconds and an afternoon.

    A server without partial clone (`uploadpack.allowFilter`) refuses that, so the request DEGRADES
    to the shallow clone rather than to nothing: the backfill is then exactly as able as it was
    before this parameter existed, and `read_history` names the shallow checkout rather than
    reporting a quiet repository."""
    try:
        # THE PERSON'S REPOSITORY IS SERVED BY ITS OWNER (#733), on both attempts
        with gitowner.upload_pack(clone_url) as served:
            tmp, rc, out = _clone(clone_url, base, history, served)
    except gitowner.Refused as exc:
        return None, scrub(str(exc))
    if rc != 0:
        # REMOVED HERE, because the caller registers the directory for cleanup only when it gets
        # one back — so a failed clone left an empty directory in /tmp on every retry, and the
        # retries are exactly what a wrong branch name or a missing credential produces.
        shutil.rmtree(tmp, ignore_errors=True)
        return None, tail(out, 300)
    # The clone's origin still carries the tokened URL in .git/config — and this checkout goes
    # on to HOST AGENTS (the backfill's ask pass reads the tree) and into the BOX PROOF, which
    # mounts it where the client's own setup:/validate: commands run. Nothing downstream needs
    # origin: every push passes the URL explicitly. So the credential leaves the tree the
    # moment the clone lands — the same rule repo_cache and the tech-lead's diagnosis clone
    # already enforce (adversarial review, 2026-08-13).
    _git(gitpin.pinned(["-C", str(tmp), "remote", "set-url", "--", "origin",
                        re.sub(r"(https://)[^@/\s]+@", r"\1", clone_url)]))
    return tmp, ""


def _clone(clone_url: str, base: str, history: bool,
           served: list[str]) -> tuple[Path, int, str]:
    """`clone_for_proposal`'s clone, and its shallow retry: `(where, code, what git said)`."""
    tmp = Path(tempfile.mkdtemp(prefix="beeverforge-manifest-"))
    shallow = gitpin.pinned(["clone", "--no-local", "--depth", "1", *served,
                             *(["--branch", base] if base else []), "--", clone_url, str(tmp)])
    # A PARTIAL CLONE OF A PERSON'S REPOSITORY IS WHOLE (#893). Its blobs stay behind and git
    # fetches them later, from `origin`, as whoever reads the clone: as root, which that
    # repository refuses or is left files of. The served side cannot be carried there (it names
    # a home gone with the call), and a repository on this machine costs nothing to copy.
    kind = [] if served else ["--filter=blob:none"]
    rc, out = (_git(gitpin.pinned(["clone", "--no-local", *kind, *served,
                                   *(["--branch", base] if base else []), "--", clone_url,
                                   str(tmp)]))
               if history else _git(shallow))
    if history and rc != 0 and not served:
        # `git clone` refuses a target directory that is not empty, and a failed clone leaves one
        # behind — so the retry cannot reuse `tmp` without this. Same reason as the branch below.
        log.info("partial clone refused, falling back to a shallow checkout: %s",
                 scrub(out)[-200:])
        shutil.rmtree(tmp, ignore_errors=True)
        tmp = Path(tempfile.mkdtemp(prefix="beeverforge-manifest-"))
        shallow[-1] = str(tmp)
        rc, out = _git(shallow)
    return tmp, rc, out


def already_proposed(forge, repo: str, branch: str = BRANCH) -> str | None:
    """The pull request still OPEN for this branch — `""` for none, `None` for "could not ask".

    THE `None` ARM IS WHY THIS GOES THROUGH THE PORT: a `gh` lookup answers "" both for "never
    proposed" and for "could not reach the repository", and a caller writing
    `if not found: propose()` files the duplicate on the transient failure.

    STILL OPEN, not ever-proposed, and that difference is the whole verb. `pr_for_head` answers
    for ANY state by design — the product module wants that, because a requirement proposed once
    must never be proposed twice. A MANIFEST is the opposite: the first proposal is meant to be
    merged, and after that the project may legitimately need a corrected one. Reading the merged
    pull request as "already proposed" locked the verb for ever — every later run returned the
    old PR's URL and wrote nothing (pre-commit adversarial review, 2026-08-12). So the state is
    checked, and anything that is not open is treated as "propose again"."""
    if forge is None:
        return None
    try:
        found = (forge.pr_for_head(branch, repo=repo) or "").strip()
    except Exception:  # noqa: BLE001 — unreadable is not "there is none"
        log.info("could not ask %s whether %s was already proposed", repo, branch, exc_info=True)
        return None
    if not found:
        return ""
    try:
        state = (forge.pr_status(pr=found, repo=repo) or "").strip().lower()
    except Exception:  # noqa: BLE001 — the same rule as above: unreadable is not "it is closed"
        log.info("could not read the state of %s — treating it as still open, because "
                 "proposing over an open review is worse than not proposing", found,
                 exc_info=True)
        return found
    if state in ("merged", "closed", "abandoned", "completed"):
        log.info("the previous manifest proposal on %s is %s — proposing a fresh one",
                 branch, state)
        return ""
    return found


#: A provider saying "you are out of budget", in the words each one uses. Matched to tell a
#: WAIT from a FAILURE: the first clears by itself at a known time and the operator needs only
#: to be told when; the second needs them to do something. Reported as one thing, the wait reads
#: as a broken platform — which is how the pilot met it (2026-08-14).
_RATE_LIMITED = re.compile(
    r"rate limit|secondary rate|too many requests|\b429\b|abuse detection|quota exceeded",
    re.I)


def rate_limited(text: str) -> bool:
    """Whether a provider's refusal is a budget wait rather than a failure."""
    return bool(_RATE_LIMITED.search(text or ""))


#: Whether the LAST review request refused for budget. A module-level flag rather than a return
#: value because `open_review_request` promises `str` to several callers and widening that shape
#: would put a tuple through every one of them for a sentence only two of them say.
_LAST_WAS_RATE_LIMIT = False


def last_error_was_rate_limit() -> bool:
    """Whether the most recent `open_review_request` failed on a budget wait."""
    return _LAST_WAS_RATE_LIMIT


def open_review_request(forge, *, repo: str, head: str, base: str, title: str, body: str) -> str:
    """Open the pull request, or `""` — never a raise, because by the time this runs the
    manifest is committed and pushed, and losing that half to report the ceremony's failure
    tells the operator less than the branch name does."""
    global _LAST_WAS_RATE_LIMIT
    _LAST_WAS_RATE_LIMIT = False
    try:
        return (forge.open_pr(head=head, base=base, title=title, body=body, repo=repo)
                or "").strip()
    except Exception as exc:  # noqa: BLE001 — every provider's failure means the same here
        # A BUDGET WAIT IS NOT A FAILURE, and calling it one costs an hour of somebody
        # re-running a command that cannot work yet. Named here rather than at the call site
        # because this is where the provider's own words arrive.
        if rate_limited(str(exc)):
            _LAST_WAS_RATE_LIMIT = True
            log.warning("BEEVERFORGE_PR_RATE_LIMITED repo=%s head=%s — the branch is pushed; "
                        "the review request is waiting on the API budget", repo, head)
        else:
            log.error("BEEVERFORGE_MANIFEST_PR_CREATE_FAILED repo=%s head=%s (%s) — the manifest "
                      "is committed and pushed; only the review request did not open",
                      repo, head, exc)
        return ""


SAME, OLDER, A_PERSONS = "same", "older", "a person's"
#: What a branch beside a person's is named after: it says why it is not the platform's usual one.
BESIDE_A_PERSONS = "-beside-a-hand-edit"


def _the_file_there(checkout: Path, path: str) -> tuple[bool, dict[str, str]]:
    """`(read, {file: text})` of `path` on the fetched branch: the one file, or a folder's files."""
    rc, listed = _git(["ls-tree", "-r", "--name-only", "FETCH_HEAD", "--", path], cwd=checkout)
    if rc != 0:
        return False, {}
    found: dict[str, str] = {}
    for name in [n for n in listed.splitlines() if n.strip()]:
        rc, text = _git(["show", f"FETCH_HEAD:{name}"], cwd=checkout)
        if rc != 0:
            return False, {}
        found[name] = text
    return True, found


def _what_a_left_over_branch_holds(checkout: Path, clone_url: str, branch: str,
                                   paths: tuple[str, ...]) -> str:
    """`SAME` when the left-over `branch` carries the very files this run just wrote (a folder, as
    its files), `A_PERSONS` when a commit beyond the base is not the platform's own (a person
    corrected it, and a forced push would lose that), else `OLDER`: an earlier reading, written
    anew. What cannot be told (the branch cannot be fetched or read) is `SAME`, so the earlier
    promise holds: a branch pushed and never opened is finished, not pushed again."""
    from beeverforge.credentials import bot_identity

    rc, _ = _git(gitpin.pinned(["fetch", "--quiet", "--", clone_url,
                                f"refs/heads/{branch}"]), cwd=checkout)
    if rc != 0:
        return SAME
    bot = bot_identity()
    rc, who = _git(["log", "--format=%an|%ae|%cn|%ce", "HEAD..FETCH_HEAD"], cwd=checkout)
    if rc == 0 and any(set(line.split("|")) - {bot.name, bot.email}
                       for line in who.splitlines() if line.strip()):
        return A_PERSONS
    for path in paths:
        read, there = _the_file_there(checkout, path)
        mine_at = checkout / path
        if mine_at.is_dir():
            mine = {p.relative_to(checkout).as_posix(): p.read_text(errors="replace")
                    for p in mine_at.rglob("*") if p.is_file() and ".git" not in p.parts}
        else:
            try:
                mine = {path: mine_at.read_text()}
            except OSError:
                return SAME
        if not read:
            return SAME
        if set(mine) != set(there) or any(mine[k].strip() != there[k].strip() for k in mine):
            return OLDER
    return SAME


def propose(*, checkout: Path, manifest_path: str, repo: str, clone_url: str, base: str,
            forge, project_name: str, summary: str = "", branch: str = BRANCH,
            extra_paths: list[str] | None = None,
            title: str = "", body: str = "", message: str = "") -> Proposal:
    """Commit the manifest already written into `checkout` and open the pull request.

    The files are written by the caller — `env apply` composes and validates the manifest, and
    this module has no opinion about content beyond where it goes. `extra_paths` is the onboard
    verb's half (2026-08-13): the same pull request carries the module map (`knowledge/`), so
    the reviewer merges ONE declaration of how the repo is built, validated and navigated.
    `title`/`body` override the manifest-shaped defaults when the PR is about more than the
    manifest; empty keeps today's words byte for byte. `message` does the same for the commit:
    a preview's proposal (`preview_propose.py`) declares how the product is previewed, not how
    it is built and validated, and its history should not say otherwise."""
    # BEFORE THE FORGE IS ASKED ANYTHING, because this is a question about the paths handed in
    # and nothing else. Both callers already refuse such a value before they write — this is the
    # backstop that keeps the NEXT caller from staging a file outside the clone, where `git add`
    # answers with its own words about a path the platform composed (GitHub issue #259).
    for path in (manifest_path, *(extra_paths or ())):
        if leaves_the_repository(path):
            return Proposal(ok=False, ref=branch,
                            detail=f"{path} is outside the repository, and a pull request on "
                                   f"{repo} carries only files that live in it — nothing was "
                                   f"staged, committed or pushed. Name it relative to the "
                                   f"repository root.")
    pushed_already = already_proposed(forge, repo, branch)
    if pushed_already is None:
        return Proposal(ok=False, ref=branch,
                        detail=f"could not ask {repo} whether this manifest was already "
                               f"proposed, so nothing was pushed — asking again in a moment is "
                               f"safer than opening a second pull request")
    if pushed_already.strip():
        return Proposal(ok=True, url=pushed_already.strip(), ref=branch, existed=True,
                        detail=f"the manifest was already proposed on {branch}")

    try:
        branches = {str(b) for b in (forge.list_branches(repo=repo) or ())}
    except Exception:  # noqa: BLE001 — an unreadable branch list is not a reason to write twice
        log.info("could not list %s's branches before proposing a manifest", repo, exc_info=True)
        branches = set()
    held = (_what_a_left_over_branch_holds(checkout, clone_url, branch,
                                           (manifest_path, *(extra_paths or ())))
            if branch in branches else "")
    beside = ""
    if held == A_PERSONS:
        # A PERSON'S CORRECTION IS NEVER OVERWRITTEN: the new proposal goes to a branch of its own
        beside, branch = branch, branch + BESIDE_A_PERSONS
    if held == SAME:
        # A BRANCH THAT HOLDS AN OLDER PROPOSAL IS NOT FINISHED, it is written anew below.
        # THE WEDGE ARM. The branch exists with no OPEN pull request on it. Two very different
        # histories put it there: an attempt that pushed and then died (finish it — open the
        # review request on what it pushed), or a proposal that was MERGED and left its ref
        # behind (there the forge refuses the zero-diff PR, and returning failure wedged the
        # verb permanently on every repository where it had already worked once — adversarial
        # review, 2026-08-13). The forge's answer tells the two apart, so a refused open FALLS
        # THROUGH to a fresh proposal instead of reporting a defect that is not there; the
        # force-push below overwrites the leftover ref, which is the platform's own.
        url = open_review_request(
            forge, repo=repo, head=branch, base=base,
            title=f"BeeverForge: declare how to build and validate {project_name}",
            body="This branch was pushed by an earlier attempt that never opened its pull "
                 "request. Opening it now — the content is that attempt's.")
        if url:
            return Proposal(ok=True, url=url, ref=branch, existed=True,
                            detail="the branch was already pushed; the review request was the "
                                   "part still missing, and it is open now")
        log.info("%s exists on %s but a review request would not open on it (likely a merged "
                 "proposal's leftover ref) — proposing fresh over it", branch, repo)

    rc, out = _in_the_checkout(["checkout", "-b", branch], checkout)
    if rc != 0:
        return Proposal(ok=False, ref=branch, detail=f"could not create {branch}: "
                                                     f"{scrub(out)[-200:]}")
    for path in (manifest_path, *(extra_paths or ())):
        rc, out = _in_the_checkout(["add", "--", path], checkout)
        if rc != 0:
            # a gitignored path silently staging nothing would surface two steps later as
            # "nothing to commit" — a misleading refusal about a file that exists
            return Proposal(ok=False, ref=branch,
                            detail=f"could not stage {path}: {scrub(out)[-200:]}")
    rc, out = _in_the_checkout(
        ["commit", "-m",
         message or
         f"chore: declare how BeeverForge builds and validates {project_name}\n\n"
         f"{summary or 'Proposed from the repository, for a human to correct.'}"], checkout)
    if rc != 0:
        return Proposal(ok=False, ref=branch,
                        detail=f"nothing to commit: {scrub(out)[-200:]}")
    # --force: this is the platform's OWN dedicated proposal branch, never a client's. A
    # previous proposal that was merged or closed leaves the ref behind, and a plain `push -u`
    # is then rejected as non-fast-forward — which would wedge the verb permanently on exactly
    # the repositories where it had already worked once. Same rule, same reason, as
    # `product init`'s onboarding branch.
    rc, out = _push(checkout, branch, clone_url)
    if rc != 0:
        return Proposal(ok=False, ref=branch,
                        detail=f"could not push {branch}: {tail(out)}")

    url = open_review_request(
        forge, repo=repo, head=branch, base=base,
        title=title or f"BeeverForge: declare how to build and validate {project_name}",
        body=body or "\n".join([
            f"`{manifest_path}` declares what BeeverForge runs against this repository: the "
            f"setup commands, the validation gates it reads exit codes from, and the merge "
            f"policy.",
            "",
            "**It was read from this repository, not invented** — every field was proposed from "
            "what is actually here, and the fields nothing could answer were left out rather "
            "than guessed. The one that matters most is `validate.test`: a guessed test command "
            "that exits 0 having tested nothing is worse than none at all.",
            "",
            "Correct anything that is wrong and merge. Until this is merged, the factory has no "
            "declaration to obey for this repository.",
        ]))
    if not url:
        return Proposal(ok=True, ref=branch,
                        detail=f"the manifest is committed and pushed on {branch}, but the pull "
                               f"request did not open — open it by hand against {base}")
    return Proposal(ok=True, url=url, ref=branch,
                    detail=f"proposed as a pull request on {branch}" + (
                        f"; {beside} was corrected by hand and is left as it is" if beside else ""))
