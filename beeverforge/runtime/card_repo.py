"""C-18 — the product owns the board; the repository travels ON the ticket.

MOVED OUT OF `runtime/temporal/activities.py`, and the reason is a defect this cost. The view lived
beside the Temporal activities, so only the durable path applied it: `beeverforge run` called
`build_runner(project, issue)` with the raw registry entry and edited the DEFAULT repository
whatever the card said.

Found on the first real multi-repo ticket. `Deskline/fx-dsk-ui#15` — a card about the
TypeScript UI — produced a PR against `fx-dsk-flows` editing `src/Admissao.cs`, the .NET backend.
The independent review rejected it (score 10, *"the diff only modifies the .NET backend but the
ticket's entire premise is the UI"*), which is the guard working; the routing that put it there is
what this move fixes.

The CLI is what an operator uses to try the platform, and what an onboarding session would use in
front of a client's developers. A capability that works on the poller and not there is a capability
that is missing exactly when somebody is watching.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

log = logging.getLogger("beeverforge.c18")


def _default_repo(project) -> str:
    """The project's own repository: the forge's over the tracker's, `""` when neither names one."""
    return (project.forge.repo if project.forge else None) or project.tracker.repo or ""


def _ref_repo(project, ref) -> tuple[str, str]:
    """(the repository this ref's change lives in, the bare ref) — C-18.

    A ref may carry its own repository (`owner/name#3`): one board routes cards to several source
    repos, so the repo every downstream act needs — the clone, the PR, the issue URL — comes from
    the REF first, then from the BOARD when its refs cannot say it and it keeps each card's
    repository beside it (#1288), and is the project's default only when neither names one. The
    default keeps the forge-over-tracker precedence every site used before this existed.

    WHERE THE CHANGE LIVES, AND NOT WHICH CARD IT IS. A card of the platform's own board is its
    number whatever its repository (`as_spelled` below); RAISES when that board could not be read,
    since an unread card is not a card of the project's own repository."""
    from beeverforge.contracts.refs import split_repo_ref

    default = _default_repo(project)
    repo, bare = split_repo_ref(ref, "")
    if repo:
        return repo, bare
    held = _kept_beside_the_card(project, bare)
    return (held if held and not _is_default_repo(project, held) else default), bare


def as_spelled(project, ref) -> tuple[str, str]:
    """(the repository the REF itself names, else the project's own; the bare ref): WHICH CARD a ref
    is, for whoever compares two refs or keeps something under one. A number is unique on the
    board that gave it, so nothing is asked of the board."""
    from beeverforge.contracts.refs import split_repo_ref

    return split_repo_ref(ref, _default_repo(project))


def _kept_beside_the_card(project, bare: str) -> str:
    """The repository the project's board keeps beside card `bare` (`HoldsTheRepository`), as the
    forge is asked for it; `""` for none, and from a board whose refs say it themselves."""
    from beeverforge.adapters.tracker.registry import build_tracker, holds_the_repository

    if not bare or not holds_the_repository(project):
        return ""
    return coordinate(build_tracker(project).repository_of(bare))


def coordinate(repo: object) -> str:
    """`repo` as a forge is asked for it: what was written, but for a pasted address, which is
    reduced to the repository it names (`sources:` takes either)."""
    from beeverforge.product.config import normalize_repo

    text = str(repo or "").strip().strip("/")
    return normalize_repo(text) if "://" in text or text.startswith("git@") else text


def repositories(project) -> dict[str, str]:
    """`{ref: repository}` for the cards of the project's board whose change is in another
    repository than the project's own, where the board keeps it beside them — one read of the board,
    for a caller that asks about many cards. `{}` from a board whose refs say it. RAISES when the
    board could not be read."""
    from beeverforge.adapters.tracker.registry import build_tracker, holds_the_repository

    if not holds_the_repository(project):
        return {}
    return {ref: repo for ref, said in build_tracker(project).repositories().items()
            if (repo := coordinate(said)) and not _is_default_repo(project, repo)}


# ── the branch a card's change is on ────────────────────────────────────────────────────────────

def branch_id(project, ref) -> str:
    """What names the branch of `ref`'s change (`namespace.job_branch`): the card's bare ref — and,
    for a card this project's board keeps for ANOTHER repository, the project beside it.

    A BOARD THAT NUMBERS ITS OWN CARDS NUMBERS THEM FOR ITS PROJECT, NOT FOR THE REPOSITORY. In
    the project's own repository the number is enough, and stays the name it always was. In another
    one it is not: a second project of the product, with a board of its own, has its own card 4, and
    two cards on `beeverforge/4` of one repository would each find the other's pull request."""
    from beeverforge.contracts.refs import split_repo_ref

    named, bare = split_repo_ref(ref, "")
    if named:
        return bare
    held = _kept_beside_the_card(project, bare)
    return beside_the_project(project.name, bare) \
        if held and not _is_default_repo(project, held) else bare


def beside_the_project(project_name: str, bare: str) -> str:
    """`bare` with its project: two dashes, since a later change of a card adds one and a number. A
    project's name is free text and a branch's is not, so what git refuses is a dash."""
    import re

    named = re.sub(r"[^A-Za-z0-9_.-]+|\.{2,}", "-", project_name).strip(".-")
    return f"{named or 'project'}--{bare}"


def branch_id_of_a_job(project, issue) -> str:
    """`branch_id` as whoever starts a job stamps it (`JobParams.branch_id`), the workflow reading
    no board: `""` where the card's own ref names its branch, which is every card but those of
    another repository on a board that keeps it beside them."""
    from beeverforge.contracts.refs import split_repo_ref

    found = branch_id(project, issue)
    return "" if found == split_repo_ref(issue, "")[1] else found


def branch_of(project, ref, change: int = 0) -> str:
    """The branch of `ref`'s change number `change`, in the repository it lives in (`_ref_repo`),
    under the prefix its job works with (`job_branch.prefix_of`, #742)."""
    from beeverforge import namespace
    from beeverforge.runtime import job_branch

    return namespace.job_branch(branch_id(project, ref), change,
                                prefix=job_branch.prefix_of(project, ref))


def names_a_repository(project, ref) -> bool:
    """Whether anything says which repository `ref`'s change is in: the ref, or the board beside it.
    A card nothing says it of is the project's own, and is asked about exactly as before."""
    from beeverforge.contracts.refs import split_repo_ref

    named, bare = split_repo_ref(ref, "")
    return bool(named or _kept_beside_the_card(project, bare))


def asked_of_its_repository(project, ref) -> dict[str, str]:
    """`{"repo": …}` for a forge asked about `ref`'s change when it is in another repository than
    the project's own, `{}` for one of the project's own — whose call is the one it always was."""
    if not names_a_repository(project, ref):
        return {}
    repo, _bare = _ref_repo(project, ref)
    return {} if _is_default_repo(project, repo) else {"repo": repo}


# ── the project as one repository of it is worked ───────────────────────────────────────────────

def _runner_view(project, ref) -> tuple[object, str]:
    """`(the project as THIS CARD'S repository sees it, the checkout key)` — C-18.

    FOUND LIVE (fx-multirepo web#1, 2026-08-04). C-18 routed the board, the tracker, the Fargate
    box and the preflight clone through the ref — and left the LOCAL runner reading
    `project.repo_path`. So a qualified card cloned the project's DEFAULT repository, the agent
    edited files that belonged to another product, and `gh pr create` refused with "No commits
    between main and sdlc/1" — the only reason nothing worse happened is that the default repo had
    just merged a branch of that name.

    A VIEW, not a mutation: the registry entry is shared, and rewriting it would leak this card's
    repository into every later job. `name` deliberately does NOT change — journals, the log dir,
    the channel and the board all belong to the PRODUCT, and only the checkout and the container
    need to tell two repositories apart."""
    return repository_view(project, _ref_repo(project, ref)[0])


def manifest_of(project, ref):
    """The manifest of the repository `ref`'s change is in, as `load_manifest` reads the project's
    own — which it is, by that same read, for every card of it. Raises as that does."""
    from beeverforge.factory import resolve_repo_path
    from beeverforge.loader import load_manifest

    view, key = _runner_view(project, ref)
    if key == project.name:
        return load_manifest(project)
    return load_manifest(view, repo_root=resolve_repo_path(view, cache_key=key))


def repository_view(project, card_repo: str) -> tuple[object, str]:
    """`_runner_view` for a repository given by its NAME rather than by a card of it — a box proved
    for one, a map drawn of one. A bare name is that repository, and the project's own only when
    it is the project's own: read as a ref (`web#0`), it named nothing, and the box of the
    project's own repository was proven in its place under its own key."""
    default = _default_repo(project)
    if _is_default_repo(project, card_repo):
        return project, project.name

    def _at(axis):
        return axis.model_copy(update={"repo": card_repo}) if axis is not None else None

    from beeverforge.adapters.forge.registry import addresses_by_path, clone_url_for, standing_in

    raw = (project.repo_path or "").strip()
    # THE SLUG SWAP STAYS, because it is the only thing that preserves a host nobody declared: a
    # GitHub Enterprise deployment registers `https://ghe.acme.com/...`, and composing a URL from
    # the forge would send that clone to the public internet. What was wrong underneath it was the
    # FALLBACK — a bare `github.com` literal for any registered path the slug did not appear in.
    #
    # AND THE SWAP HAD AN ASYMMETRY THAT ONLY A SECOND PROVIDER COULD SHOW. `default` comes from
    # the registry (`fx-ado`), while C-18 mints the card's repo already qualified
    # (`{project}/fx-dsk-ui`), because a bare one does not survive `split_repo_ref`. Substituting
    # the second for the first inside `…/{project}/_git/fx-ado` produced
    # `…/_git/{project}/fx-dsk-ui` — a doubled segment, and a 404 that reads like a repository
    # somebody forgot to create. So the replacement is taken at the SAME qualification level as the
    # coordinate the URL already carries: GitHub's `owner/name` swaps whole, Azure's swaps its leaf.
    replacement = card_repo
    if default.count("/") < card_repo.count("/"):
        replacement = card_repo.rsplit("/", 1)[-1]
    # A FORGE WHOSE REPOSITORIES ARE DIRECTORIES IS ASKED: a path does not spell its repository, and
    # two projects of one product live wherever each was registered.
    if default and default in raw and not addresses_by_path(project):
        # THE LAST PLACE IT IS WRITTEN, which is the repository's own: a project or an organisation
        # may carry the same word (`…/web-platform/_git/web`)
        head, _, tail = raw.rpartition(default)
        repo_path = f"{head}{replacement}{tail}"
    else:
        # No slug to swap: ASK THE FORGE rather than composing a vendor's URL by hand.
        try:
            repo_path = clone_url_for(project, card_repo, token=None)
        except Exception as exc:  # noqa: BLE001 — an unresolvable forge must not kill the view
            log.warning(
                "could not compose a checkout URL for %s on %s (%s) — keeping the project's own, "
                "so this card would run against the DEFAULT repository",
                _without_userinfo(card_repo), getattr(project, "name", "?"), str(exc)[:140])
            repo_path = raw
    view = project.model_copy(update={
        "repo_path": repo_path,
        # THE TRACKER DOES NOT MOVE, AND THAT IS C-18'S OWN SENTENCE: the board belongs to the
        # PRODUCT; only the checkout and the container need to tell two repositories apart.
        #
        # It was moved anyway, and GitHub hid it. There a card's repository IS the repository its
        # issue lives in, so rewriting `tracker.repo` was merely redundant — every method already
        # resolves the card's repo per operation through `_locate` → `split_repo_ref`.
        #
        # On Azure DevOps the two are different LEVELS. `tracker.repo` names the ADO PROJECT that
        # holds the work items (`Deskline`); the card's repository is one of the N git repos
        # inside it. Rewriting the first with the second produced
        # `/Deskline/fx-dsk-ui/_apis/wit/workitems/15` and a 404 about a missing CONTROLLER —
        # an error that reads like a platform routing bug rather than a coordinate mistake.
        # Found on the first real multi-repo card, which is the first time the two levels differed.
        "tracker": project.tracker,
        "forge": standing_in(project, _at(project.forge), card_repo),
        "ci": _at(project.ci),
    })
    return view, _checkout_key(project, card_repo)


def runs_elsewhere(project, belongs_to: str | None) -> str:
    """The repository a card's change belongs to when it is NOT the one this project's jobs run in
    — `""` when the card names none, or names this project's own (#665).

    A board that keeps every card in one place files a front the breakdown meant for another
    repository of the product here, and records where it belongs (`Ticket.belongs_to`). Run here,
    journey 0's API front changed nothing in the web repository and held the floor; the queue, the
    pickup and the pre-flight ask this, and none of them runs it."""
    repo = str(belongs_to or "").strip()
    if not repo:
        return ""
    try:
        return "" if _is_default_repo(project, repo) else repo
    except AttributeError:  # a project with no repository named: nothing to run it in either
        return repo


#: Why a card is not run in its repository from here: its board keeps every card in one place
#: and its jobs run in one repository; the product does not declare the repository; what the
#: product declares could not be read just now.
ONE_PLACE, UNDECLARED, UNREAD = "one_place", "undeclared", "unread"


@dataclass(frozen=True)
class NotRunHere:
    """Why a card whose change belongs to `home` is not started from its board."""

    home: str
    kind: str
    #: what the product does declare, for the person who has to name one of them
    declared: tuple[str, ...] = ()


def not_run_here(project, belongs_to: str | None) -> NotRunHere | None:
    """Whether a card whose change belongs to `belongs_to` can run from this project's board: None
    when it can, else why not — THE ONE QUESTION the queue, the pickup, a start by name, the
    pre-flight and whoever says a card is ready all ask (#1288).

    It runs in the project's own repository as it always did; and in another when the board keeps
    the card's repository (so the job clones that one, `_ref_repo`) and the PRODUCT DECLARES IT
    (`sources:`): what a card says is a model's word or a person's, and a repository outside the
    product is another product's code. DECLARED MEANS THE SAME REPOSITORY WRITTEN THE SAME WAY: a
    match on the name alone would clone whatever `api` the card's owner spells."""
    from beeverforge.adapters.tracker.registry import holds_the_repository
    from beeverforge.product.sources import declared_by

    home = runs_elsewhere(project, belongs_to)
    if not home:
        return None
    if not holds_the_repository(project):
        return NotRunHere(home, ONE_PLACE)
    found = declared_by(project)
    if found.error:                     # the log says it where it is asked, once (`declared_by`)
        return NotRunHere(home, UNREAD)
    if _among(found, home):
        return None
    return NotRunHere(home, UNDECLARED, tuple(spelling for _c, spelling in found.sources))


def _among(found, repo: str) -> bool:
    from beeverforge.product.config import MATCH_EXACT, repo_match

    return any(repo_match(repo, source) == MATCH_EXACT for source in found.repos)


def declares(project, repo: str) -> bool:
    """Whether the project's product declares `repo`, as it is written — False when what it declares
    could not be read."""
    from beeverforge.product.sources import declared_by

    return _among(declared_by(project), repo)


def said(project, held: NotRunHere, *, ref: str, door: str, language: str | None = None) -> str:
    """`held`, to the person at `door` (`start`, `queue`, `pickup`, `preflight`)."""
    from beeverforge.product.voice import (
        card_belongs_elsewhere,
        card_repositories_unread,
        card_repository_undeclared,
    )

    language = language if language is not None else getattr(project, "language", None)
    if held.kind == ONE_PLACE:
        return card_belongs_elsewhere(door, ref=ref, home=held.home,
                                      here=_default_repo(project) or project.name,
                                      language=language)
    if held.kind == UNREAD:
        return card_repositories_unread(door, ref=ref, home=held.home, language=language)
    return card_repository_undeclared(door, ref=ref, home=held.home, declared=held.declared,
                                      language=language)


def not_driven_here(project, ref) -> str:
    """Why card `ref` is not started by a scheduler that reads the queue and no card — `""` when it
    is: `not_run_here` of the repository its board keeps beside it."""
    from beeverforge.contracts.refs import split_repo_ref

    held = not_run_here(project, _kept_beside_the_card(project, split_repo_ref(ref, "")[1]))
    return "" if held is None else said(project, held, ref=ref, door="start")


def _is_default_repo(project, repo: str) -> bool:
    """Whether `repo` names the project's DEFAULT repository, at either qualification level.

    Azure's registry rows carry the BARE repository name (`fx-ado`) while C-18 mints every
    card's repo already qualified (`Deskline/fx-ado`) — the same level asymmetry the URL
    swap in `_runner_view` handles. Comparing the two spellings by equality filed the default
    repo under a FOREIGN key: its own checkout duplicated, its box proof recorded away from
    the project name, and every default card held by a gate looking at the wrong proof
    (adversarial review, 2026-08-13). The qualifier must still MATCH — a same-named repository
    in another ADO project is genuinely foreign."""
    default = _default_repo(project)
    if not repo or repo.casefold() == default.casefold():     # names ignore case (#385)
        return True
    if default and default.count("/") < repo.count("/") \
            and repo.rsplit("/", 1)[-1].casefold() == default.casefold():
        qualifier = repo.rsplit("/", 1)[0].casefold()
        tracker_repo = (project.tracker.repo or "") if getattr(project, "tracker", None) else ""
        forge_project = ""
        forge = getattr(project, "forge", None)
        if forge is not None:
            forge_project = str((getattr(forge, "options", None) or {}).get("project", ""))
        return qualifier in {q.casefold() for q in (tracker_repo, forge_project) if q}
    return False


def _checkout_key(project, repo: str) -> str:
    """The RepoCache key for a checkout of `repo` under this project.

    The project NAME for its default repo — byte-for-byte today's key, so no cache re-clones.
    A suffixed key for a card's foreign repo: two repositories must never share one checkout,
    or a preflight against `…-api` reads `…-web`'s manifest and sizes the wrong world.

    THE KEY IS A DIRECTORY'S NAME, a proof's file name and a word in the log, so an address typed
    with its credential gives the key of the same address without it (#206)."""
    if _is_default_repo(project, repo):
        return project.name
    flat = _without_userinfo(repo).replace("/", "--")
    # A REPOSITORY NAMED AS THE CONTEXT REPOSITORY'S CHECKOUT IS (`<project>--docs`) has a key of
    # its own: a name with no owner is written on a local forge and on Azure Repos
    from beeverforge.product.loader import DOCS_CACHE_SUFFIX

    return f"{project.name}--{flat}" if f"--{flat}" != DOCS_CACHE_SUFFIX \
        else f"{project.name}--repository--{flat}"


def _without_userinfo(repo: str) -> str:
    """`repo` without the `user:token@` a clone URL may carry; every other spelling as it came, so
    the checkout it already has is found. `git@` stays: it is the user a forge's SSH address names.

    NOT THE LOG'S SCRUB: that one reads the secrets of the process it runs in and writes a marker
    with spaces, and a key must be one name in every process. Up to the LAST `@` before the path,
    so a password with an `@` in it leaves nothing behind.

    TYPED WITH NO SCHEME, only `user:secret@host/…` is one: `deploy@host:owner/name` is an SSH
    address, and a path that holds an `@` has no host after it."""
    scheme, there, rest = repo.partition("://")
    if not there:
        scheme, rest = "", repo
    authority, slash, path = rest.partition("/")
    user, at, host = authority.rpartition("@")
    if not at or user == "git" or (not there and (":" not in user or not slash)):
        return repo
    return f"{scheme}{there}{host}{slash}{path}"
