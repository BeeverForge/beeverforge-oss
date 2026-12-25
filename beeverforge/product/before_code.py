"""A product that starts before its code (#992) — the act that begins that state and the act that
ends it.

WHY THIS EXISTS. Every product the core knew was born with code: `project add` requires a
repository, and the context repository's `.beeverforge/product.yaml` lists the product's sources.
A product whose requirements and design come first — written with the product owner, imported,
brought in by any client — had no code repository to register, and people created an empty one so
the command had something to point at. The factory then held a repository nobody asked for, and
everything that reads code read an empty tree as if it were the product.

THE STATE IS ONE FIELD. `contracts.project.before_its_code`: the registry names no code repository
(`repo_path` is empty) and the product's context repository is set. What works then is everything
that lives in the context — the product owner's conversation, writing and accepting requirements,
the documents and decisions; what needs code waits, by name: `perform` refuses every row that
`needs_code`, the poller does not pick the project up, a box is not proved for it, and a
breakdown into cards says it waits (`voice.breakdown_waits_for_code`).

TWO ACTS, BOTH CATALOGUE ROWS, so the command line and `POST /api/act/{name}` reach the same code:

    start_before_code   register the project with its context repository and no code
                        repository
    first_source        give it its code repository: the first entry of `sources:`, then the
                        registry's `repo_path` and axes — and the breakdown needs no other step

THE REGISTRY ASKED, THE CONTEXT WRITTEN, THE REGISTRY WRITTEN — in that order, and the order is
what makes a half-done first source safe to run again. Every refusal the registry would make (a
code repository given twice, a deployment spanning two GitHub organisations) is asked before
anything is pushed (`ProjectRegistry.check_code`). Then the context: written the other way, a
registry that names the code while `sources:` does not list it is a product the module refuses as
a membership conflict — the role goes off. Written this way, a context that lists the source while
the registry does not yet is a product whose role stays off until the next run records it. Only a
registry somebody else changed during the push can still refuse after it, and its sentence names
what changed.

ONE DECLARATION PER ACT. A context whose `sources:` already lists repositories is a product that
has started: the first source is found there when its context lists it, and refused when the
context lists others and not it, because listing it would make the membership and the
authorisation in one act (ADR-0019 keeps them two declarations that check each other).

NOT A PLACEHOLDER. Nothing here creates a code repository: the factory would then maintain one
nobody asked for. On the runtime whose forge is this machine the CONTEXT repository is created
when it does not exist, as `project init` creates one there — it is a directory the installation
owns, so there is nobody to ask (ADR-0049 D9). On a hosted forge the context repository is the
organisation's to create, as it always was.
"""

from __future__ import annotations

import logging
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from beeverforge import gitcredential, gitowner, gitpin

log = logging.getLogger("beeverforge.product.before_code")

#: The kinds of refusal these acts make, in the action layer's words — the row maps them.
INVALID = "invalid"
CONFLICT = "conflict"
UNAVAILABLE = "unavailable"

#: How long a git command against the context repository may take. A clone of a context
#: repository is documents, never a codebase.
_GIT_TIMEOUT = 180


class Refused(Exception):
    """Nothing was done, or nothing more than the sentence says, and why — in one of the three
    kinds above."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


@dataclass(frozen=True)
class Started:
    """A product started before its code: where its context is, and whether it can be read."""

    project: str
    docs_repo: str
    kind: str
    #: registered by this call; False when it found the same product already started (a retry)
    registered: bool
    #: the context repository was created on this runtime by this call
    created: bool = False
    reachable: bool = False
    why: str = ""
    #: whether the product module is on for it now, and the module's own reason when it is not
    active: bool = False
    reason: str = ""
    #: the link's own kind (`product.config.ProductLink.kind`) — `conflict` is a context that
    #: belongs to another product, which no declaration written into it would fix
    link: str = ""


@dataclass(frozen=True)
class Sourced:
    """A product's first source: what `sources:` lists for it and where its code is."""

    project: str
    repo_path: str
    entry: str
    docs_repo: str
    #: `sources:` gained the entry in this call; False when the context already listed it
    listed_now: bool
    #: the accepted requirements whose breakdown waited for the code, in number order
    waiting: tuple[int, ...] = field(default_factory=tuple)
    #: the repository was created by this call (`product_first_source` with `create`)
    created: bool = False
    #: a second run found the repository already there, and this call changed nothing in it
    found: bool = False
    #: the template the person named, or "" for an empty repository
    template: str = ""
    #: what the repository is to hold: language, framework and build, each with where it came from
    holds: dict[str, str] = field(default_factory=dict)
    hold_sources: dict[str, str] = field(default_factory=dict)
    #: what the create plan said before the repository was made
    plan: dict[str, object] = field(default_factory=dict)


# ── start ──────────────────────────────────────────────────────────────────────────────────────

def context_kind(ref: str, provider: str = "") -> str:
    """The forge kind a context repository reference belongs to, by a rule somebody can state:

    1. **the operator named a kind** — theirs, once the address may belong to it (`foreign_host`);
    2. **a URL** — the kind whose host it is, and a host nobody implements is refused by name;
    3. **`owner/name`** — GitHub's shape;
    4. **one bare name** — the runtime whose forge is this machine, where a context repository is
       a short name the installation owns (`project init` names one `<project>-context`).

    An Azure DevOps context is reached by (2): its clone URL is what carries its organisation and
    project. RAISES `Refused`."""
    from beeverforge import doors

    chosen = (provider or "").strip().lower()
    raw = (ref or "").strip()
    try:
        foreign = doors.foreign_host(raw, provider=chosen)
    except ValueError as exc:
        raise Refused(INVALID, str(exc)) from None
    if foreign:
        raise Refused(INVALID, doors.foreign_refusal(foreign))
    if chosen:
        return chosen
    if "://" in raw or raw.startswith("git@"):
        return doors.host_owner(raw) or "github"
    return "github" if "/" in raw.strip("/") else "local"


def context_axes(name: str, ref: str, kind: str, *, token_env: str = "") -> tuple[str, dict]:
    """`(docs_repo, axes)` for a project of `kind` whose only repository is the context at `ref`.

    EVERY AXIS NAMES NO CODE REPOSITORY, on every kind, and that is the state: `_source_repo` reads
    nothing for a hosted kind, so no repository of the project's is a member of anything until its
    first source. A local project's axes carry its own name as their `repo`, as `project add`
    writes them, because the local rows key their board and their pull requests by it. RAISES
    `Refused`."""
    from beeverforge import doors
    from beeverforge.contracts.project import ProviderRef
    from beeverforge.product.config import normalize_repo

    options = {"token_env": token_env} if token_env else {}
    raw = (ref or "").strip()
    if kind == "local":
        coordinate = raw.strip("/")
        if coordinate == name:
            # ON THIS RUNTIME THE PROJECT'S OWN NAME IS ITS CODE: the local forge answers it with
            # the project's `repo_path`, so a context of the same name would resolve to nothing
            raise Refused(INVALID, f"a context repository cannot be called {name!r} on this "
                                   f"runtime — that name is the project's own code; call it "
                                   f"`{name}-context`")
        local = {"kind": "local", "repo": name, "options": {}}
        return coordinate, {"tracker": ProviderRef(**local), "forge": ProviderRef(**local),
                            "ci": ProviderRef(kind="none", repo=name, options={})}
    if kind == "azure_devops":
        org, ado_project, repository = doors.ado_coordinates(raw)
        if not (org and ado_project and repository):
            raise Refused(INVALID, f"{ref!r} carries no organisation and project — on this "
                                   f"forge a context repository is named by its clone URL, "
                                   f"which carries both")
        return repository, {
            "tracker": ProviderRef(kind=kind, repo=None, options={"organization": org,
                                                                  **options}),
            "forge": ProviderRef(kind=kind, repo=None, options={"organization": org,
                                                                "project": ado_project,
                                                                **options})}
    coordinate = (doors.infer_repo(raw) if ("://" in raw or raw.startswith("git@"))
                  else raw.strip("/"))
    if not normalize_repo(coordinate) or (kind == "github" and "/" not in coordinate):
        raise Refused(INVALID, f"{ref!r} is not a repository reference — the owner and the "
                               f"name, `owner/name`, or the repository's clone URL")
    axes = {"tracker": ProviderRef(kind=kind, repo=None, options=options)}
    if kind != "github":
        axes["forge"] = ProviderRef(kind=kind, repo=None, options=dict(options))
    return coordinate, axes


def start_before_code(name: str, docs_repo: str, *, provider: str = "", token_env: str = "",
                      language: str = "") -> Started:
    """Register `name` as a product that started before its code, its context at `docs_repo`.

    CONVERGES, like `project init`: a project already started on the same context is found, not
    refused, so a run that failed after registering is finished by running it again. A project of
    that name in any other state is refused — this act never changes a registered project's code
    or context. RAISES `Refused`."""
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, before_its_code
    from beeverforge.product.config import normalize_repo
    from beeverforge.registry import ProjectRegistry

    name = (name or "").strip()
    ref = (docs_repo or "").strip()
    if not name:
        raise Refused(INVALID, "name the project: `beeverforge product start <name> "
                               "<context-repository>`")
    if not ref:
        raise Refused(INVALID, f"name {name}'s context repository: `beeverforge product start "
                               f"{name} <owner/repo>`")
    if ref.startswith("-"):
        # A VALUE THAT LOOKS LIKE AN OPTION never reaches git, which reads the context with it
        raise Refused(INVALID, f"a repository is named `owner/repo`, not {docs_repo!r}")
    kind = context_kind(ref, provider)
    coordinate, axes = context_axes(name, ref, kind, token_env=token_env)

    registry = ProjectRegistry()
    try:
        existing = registry.get(name)
    except KeyError:
        existing = None
    if existing is not None:
        theirs = getattr(getattr(existing, "product", None), "docs_repo", "") or ""
        if not before_its_code(existing):
            raise Refused(CONFLICT, f"{name} is already registered with its code "
                                    f"({existing.repo_path}) — a product that has code is not "
                                    f"started before it; its context is declared with "
                                    f"`beeverforge product declare {name} <owner/repo>`")
        if normalize_repo(theirs) != normalize_repo(coordinate):
            raise Refused(CONFLICT, f"{name} already started before its code on {theirs} — "
                                    f"declare another context with `beeverforge product declare "
                                    f"{name} <owner/repo>`")
        project, registered = existing, False
    else:
        row: dict = {"name": name, "repo_path": "", **axes,
                     "product": ProductConfig(docs_repo=coordinate)}
        if language:
            row["language"] = language
        try:
            registry.add(Project(**row))
        except ValueError as exc:
            raise Refused(CONFLICT, str(exc)) from None
        project, registered = registry.get(name), True

    created = False
    if kind == "local":
        # CREATED HERE, ON THIS RUNTIME ONLY, and seeded with no source: `sources: []` is a
        # product that has not started, which the module reads as such
        from beeverforge.product.onboard import seed_context_repository

        try:
            created, _ = seed_context_repository(project, coordinate, sources=[])
        except Exception as exc:  # noqa: BLE001 — the project is registered; the reason is said
            log.warning("could not create the context repository %s for %s (%s)", coordinate,
                        name, gitpin.without_pin(str(exc))[:200])
    reachable, why = _reachable(project, coordinate)
    active, link, reason = _link(project)
    return Started(project=name, docs_repo=coordinate, kind=kind, registered=registered,
                   created=created, reachable=reachable, why=why, active=active, reason=reason,
                   link=link)


def _reachable(project, docs_repo: str) -> tuple[bool, str]:
    """`product.onboard.context_reachability`, never raising: DECLARED IS NOT REACHED, so both
    credentials that will read the context are tried while somebody is watching."""
    from beeverforge.product.onboard import context_reachability

    try:
        return context_reachability(project, docs_repo)
    except Exception as exc:  # noqa: BLE001 — could not ask is an answer, said
        log.warning("could not ask whether %s is reachable (%s)", docs_repo, str(exc)[:200])
        return False, f"it could not be asked ({type(exc).__name__})"


def _link(project) -> tuple[bool, str, str]:
    """`(active, kind, reason)`: whether the product module is on for `project` now, the link's
    kind, and its own reason when it is not."""
    from beeverforge.product.loader import load_product_context

    try:
        link = load_product_context(project).link
    except Exception as exc:  # noqa: BLE001 — a link nobody could read is off, and said
        log.warning("could not read the product link of %s (%s)", getattr(project, "name", "?"),
                    str(exc)[:200])
        return False, "", f"its context could not be read ({type(exc).__name__})"
    return (bool(link.active), str(getattr(link, "kind", "") or ""),
            "" if link.active else str(link.reason or ""))


# ── the first source ───────────────────────────────────────────────────────────────────────────

def _first_source_row(name: str, repo_path: str, *, token_env: str = "", board_owner: str = "",
                      board_number: str = "", awaiting_box_proof: bool = False) -> tuple:
    """Everything `first_source` refuses before it reads or writes the context, and the row it
    would register: `(registry, project, would_be, entry, docs_repo, ref)`. Writes nothing."""
    from beeverforge import doors
    from beeverforge.contracts.project import Project, before_its_code
    from beeverforge.product.config import _source_repo, normalize_repo
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    project = registry.get(name)
    if not before_its_code(project):
        raise Refused(CONFLICT, f"{name} already has its code repository ({project.repo_path}) "
                                f"— a first source is given once; another repository of the "
                                f"product is listed with `beeverforge product init {name} "
                                f"--source <repository>`")
    ref = (repo_path or "").strip()
    if not ref:
        raise Refused(INVALID, f"name {name}'s code repository: `beeverforge product "
                               f"first-source {name} <repository>`")
    if ref.startswith("-"):
        raise Refused(INVALID, f"a code repository is a path or a clone URL, not {repo_path!r}")
    forge = getattr(project, "forge", None) or project.tracker
    kind = (getattr(forge, "kind", "") or "github").strip().lower()
    # ON THE CONTEXT'S FORGE, OR NOT AT ALL: the question is never "what kind is this address"
    # but "is it the kind the context is read through" — a host of another kind is refused in
    # this act's words, never in a flag the action layer does not have
    try:
        foreign = doors.foreign_host(ref, provider=kind)
    except ValueError:
        foreign = ref
    if foreign:
        raise Refused(INVALID, f"{ref!r} is not on the {kind} forge {name}'s context repository "
                               f"is read through — its code goes on the same forge, so one "
                               f"credential reads both")
    inherited = (token_env or (getattr(forge, "options", None) or {}).get("token_env")
                 or (project.tracker.options or {}).get("token_env") or "")
    try:
        axes = doors.axes_for(name, ref, provider=kind, token_env=inherited,
                              board_owner=board_owner, board_number=board_number)
    except doors.MissingCoordinates as exc:
        raise Refused(INVALID, f"{exc} — the code repository's clone URL carries them") from None
    docs_repo = project.product.docs_repo
    if kind == "azure_devops":
        docs_repo = _same_organisation(project, axes, docs_repo)
    row = {**project.model_dump(mode="json"), "repo_path": ref, "forge": None, "ci": None,
           **{axis: ref_.model_dump(mode="json") for axis, ref_ in axes.items()}}
    row["product"] = {**row["product"], "docs_repo": docs_repo}
    if awaiting_box_proof:
        row["product"] = {**row["product"], "awaiting_box_proof": True}
    would_be = Project(**row)
    entry = _source_repo(would_be)
    if not normalize_repo(entry):
        raise Refused(INVALID, f"{ref!r} names no repository this deployment's {kind} forge can "
                               f"address — on a hosted forge, give the code repository's clone "
                               f"URL")
    # THE REGISTRY'S ANSWER BEFORE THE PUSH (review of 9f18a788): a refusal it made only after
    # the context was written left a source listed there that every later run was refused over
    try:
        registry.check_code(name, would_be)
    except ValueError as exc:
        raise Refused(CONFLICT, f"{exc} — nothing was written") from None
    return registry, project, would_be, entry, docs_repo, ref


def first_source(name: str, repo_path: str, *, token_env: str = "", board_owner: str = "",
                 board_number: str = "", awaiting_box_proof: bool = False) -> Sourced:
    """Give `name`, a product that started before its code, its code repository at `repo_path`.

    THE SAME AXES `project add` WRITES (`doors.axes_for`), on the forge the context lives on: the
    context repository is read through the project's forge (`product.onboard.context_forge`), so a
    code repository on another vendor would leave the requirements unreadable. RAISES `Refused`,
    and `KeyError` for a name nobody registered."""
    registry, project, would_be, entry, docs_repo, ref = _first_source_row(
        name, repo_path, token_env=token_env, board_owner=board_owner,
        board_number=board_number, awaiting_box_proof=awaiting_box_proof)
    listed_now = _list_in_context(project, would_be, entry)
    try:
        registry.set_code(name, would_be)
    except ValueError as exc:
        raise Refused(CONFLICT, str(exc)) from None
    return Sourced(project=name, repo_path=ref, entry=entry, docs_repo=docs_repo,
                   listed_now=listed_now, waiting=_waiting(would_be))


def _same_organisation(project, axes: dict, docs_repo: str) -> str:
    """The context's name as the code's Azure DevOps project will address it. One organisation —
    the context repository is read with the code's credential; another project of it qualifies the
    name (`Project/repo`), which every later read follows, as `product declare` documents."""
    forge = getattr(project, "forge", None)
    theirs = dict(getattr(forge, "options", None) or {})
    code = dict(getattr(axes.get("forge"), "options", None) or {})
    if (theirs.get("organization") or "").lower() != (code.get("organization") or "").lower():
        raise Refused(INVALID, f"{project.name}'s context repository is in the organisation "
                               f"{theirs.get('organization')!r} and this code repository in "
                               f"{code.get('organization')!r} — a product's code and context are "
                               f"read with one organisation's credential")
    if "/" in docs_repo or (theirs.get("project") or "") == (code.get("project") or ""):
        return docs_repo
    return f"{theirs.get('project')}/{docs_repo}"


def _list_in_context(project, would_be, entry: str, *, write: bool = True) -> bool:
    """Add `entry` to `sources:` in the context's `.beeverforge/product.yaml`, under the product's
    semaphore. True when it was written now, False when the context already listed it; RAISES
    `Refused` when the context lists other repositories and not this one.

    THE FILE IS WRITTEN BY `onboard.plan`, the function `product init` writes it with: everything
    the client had in it survives, `sources:` gains the entry, and a context that does not name
    this product is refused rather than renamed. `write=False` asks for the refusals alone.
    PUSHED ONTO THE CONTEXT'S BRANCH, NOT PROPOSED: the breakdown is meant to start with no other
    step, and a write the platform makes into the context — a requirement, a decision, a fact —
    lands there under this same semaphore."""
    from beeverforge import namespace
    from beeverforge.credentials import bot_identity
    from beeverforge.onboarding.propose_manifest import scrub
    from beeverforge.product import semaphore
    from beeverforge.product.config import MATCH_EXACT, repo_match
    from beeverforge.product.onboard import PRODUCT_YAML, context_clone_url, plan

    cfg = project.product
    url = context_clone_url(project, cfg.docs_repo)
    branch = getattr(cfg, "declared_docs_branch", "") or ""
    bot = bot_identity()
    ident = ["-c", f"user.name={bot.name}", "-c", f"user.email={bot.email}"]

    def git(*args: str, cwd: Path) -> subprocess.CompletedProcess:
        # THE CONTEXT REPOSITORY A PERSON OWNS IS SERVED BY ITS OWNER (#893): the push to `origin`
        # reaches `url`, which the clone came from, and is handed the same sign-in (#744)
        with gitowner.serving(args, url) as served:
            command, env = gitcredential.signed(["git", "-C", str(cwd), *ident, *served],
                                                forge=url)
            return subprocess.run(command, capture_output=True, text=True, timeout=_GIT_TIMEOUT,
                                  check=False, env=env)

    try:
        with semaphore.held(project), tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "context"
            with gitowner.upload_pack(url) as served:
                command, env = gitcredential.signed(
                    gitpin.argv(["clone", "--no-local", "-q", *served,
                                 *(["--branch", branch] if branch else []), "--", url,
                                 str(root)]))
                cloned = subprocess.run(command, capture_output=True, text=True,
                                        timeout=_GIT_TIMEOUT, check=False, env=env)
            if cloned.returncode != 0:
                raise Refused(UNAVAILABLE, f"{project.name}'s context repository "
                                           f"{cfg.docs_repo} could not be read: "
                                           f"{scrub(cloned.stderr or '').strip()[-200:]} — "
                                           f"nothing was written")
            from beeverforge.product.loader import _read_docs_manifest

            # LISTED IN ANY SPELLING IS LISTED: `MyApp` in the file and `myapp` here are one
            # repository, already listed, so nothing is written and nothing below refuses it
            docs, _ = _read_docs_manifest(root)
            if docs is not None and any(repo_match(entry, s) == MATCH_EXACT
                                        for s in docs.sources):
                return False
            if docs is not None and docs.sources:
                # A PRODUCT THAT HAS MEMBERS ADMITS ANOTHER BY ITS CONTEXT LISTING IT — written
                # there by whoever writes the context, as a scaffold does — never by the act that
                # also registers it (review of 9f18a788)
                listed = ", ".join(repr(s) for s in docs.sources[:3]) + (
                    ", …" if len(docs.sources) > 3 else "")
                raise Refused(CONFLICT, f"{cfg.docs_repo} already lists {listed} in `sources:`, "
                                        f"and not {entry} — a product that has sources admits "
                                        f"another repository when its context lists it, not when "
                                        f"the act that registers the repository writes it there. "
                                        f"List {entry} in `sources:` and run this again, or start "
                                        f"{project.name} on a context of its own. Nothing was "
                                        f"written")
            result = plan(would_be, root, sources=[entry])
            if result.refusal:
                raise Refused(CONFLICT, result.refusal)
            if result.already_correct or not write:
                return False
            target = namespace.resolve(root, PRODUCT_YAML, project=project.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(result.product_yaml, encoding="utf-8")
            head = git("symbolic-ref", "--short", "HEAD", cwd=root)
            onto = (head.stdout or "").strip() if head.returncode == 0 else ""
            onto = branch or onto or "main"
            # STAGED WHERE IT WAS WRITTEN: the folder the context repository uses (#265).
            for args in (["add", "--", namespace.in_repo(root, PRODUCT_YAML)],
                         ["commit", "-qm", f"{project.name}: its first source, {entry}"],
                         gitpin.pinned(["push", "-q", "--", "origin", f"HEAD:{onto}"])):
                done = git(*args, cwd=root)
                if done.returncode != 0:
                    raise Refused(UNAVAILABLE, f"`sources:` in {cfg.docs_repo} could not be "
                                               f"written ({gitpin.subcommand(args)}: "
                                               f"{scrub(done.stderr or '').strip()[-200:]}) — "
                                               f"the registry was not changed, so running this "
                                               f"again is safe")
            return True
    except semaphore.Busy as exc:
        raise Refused(UNAVAILABLE, str(exc)) from None
    except gitowner.Refused as exc:
        raise Refused(UNAVAILABLE, f"{project.name}'s context repository {cfg.docs_repo} could "
                                   f"not be reached as its owner: {scrub(str(exc))} — nothing "
                                   f"was written, so running this again is safe") from None


def _waiting(project) -> tuple[int, ...]:
    """The accepted requirements whose breakdown waited for the code — every promise the product
    holds that was not read off the code, since nothing could have been broken down before it."""
    from beeverforge.product.loader import load_product_context

    try:
        corpus = load_product_context(project).corpus
    except Exception as exc:  # noqa: BLE001 — the source is recorded; this is a courtesy
        log.warning("could not read %s's requirements after its first source (%s)",
                    getattr(project, "name", "?"), str(exc)[:200])
        return ()
    if corpus is None:
        return ()
    return tuple(sorted(r.number for r in corpus.requirements
                        if r.is_promise and not r.came_from_the_code))


# ── creating the first source when it does not exist (#260) ────────────────────────────────────

#: What a code repository needs to say it is to hold, before a person agrees to create it.
_HOLDS = ("language", "framework", "build")
_HOLD_LINE = re.compile(
    r"^\s*(?:(?:#{1,6}|[-*+])\s+)?(?:\*\*|__)?(language|framework|build)(?:\*\*|__)?\s*[:=]\s*"
    r"(.+?)\s*$", re.IGNORECASE)
_HOLD_TABLE = re.compile(
    r"^\s*\|\s*(?:\*\*)?(language|framework|build)(?:\*\*)?\s*\|\s*(.+?)\s*\|", re.IGNORECASE)
_HOLD_EXTENSIONS = frozenset({".md", ".markdown", ".txt", ".yaml", ".yml", ".json", ".toml"})
#: How much of one language, framework or build value a document may name; its end is cut.
_HOLD_CHARS = 500
#: How many context documents are read for what the code repository is to hold; later ones are
#: not read.
_HOLD_FILES = 400
#: How much of a forge's refusal is quoted when creating the repository fails; its end is cut.
_FORGE_REFUSAL_CHARS = 400


def _clean_hold(value: object) -> str:
    text = " ".join(str(value or "").split()).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"', "`"):
        text = text[1:-1].strip()
    from beeverforge.runtime.failure_evidence import scrubbed

    return scrubbed(text)[:_HOLD_CHARS] if text else ""


def _holds_in_document(rel: str, text: str) -> dict[str, tuple[str, str]]:
    """The explicit language, framework and build a document states, with `path:line`.

    ONLY A LABEL SOMEBODY WROTE: an unlabelled guess from prose is exactly what the rule forbids.
    A YAML/JSON mapping is read by its own keys; a text line is read when it begins with one of the
    three labels (optionally as a bullet, a Markdown heading, in bold, or in a Markdown table)."""
    found: dict[str, tuple[str, str]] = {}

    def keep(key: str, value: object, where: str) -> None:
        key = (key or "").strip().lower()
        said = _clean_hold(value)
        if key in _HOLDS and said and key not in found:
            found[key] = (said, where)

    if Path(rel).suffix.lower() in (".yaml", ".yml", ".json", ".toml"):
        try:
            from beeverforge.util import yaml_io

            data = yaml_io.load(text)
        except Exception as exc:  # noqa: BLE001 — not a mapping we can read is no declaration
            log.info("the declaration %s could not be read as YAML (%s) — it names no hold",
                     rel, str(exc)[:120])
            data = None
        if isinstance(data, dict):
            for key, value in data.items():
                if isinstance(key, str) and isinstance(value, str | int | float):
                    keep(key, value, rel)
            for block in ("repository", "repo", "holds", "stack", "project"):
                inner = data.get(block)
                if isinstance(inner, dict):
                    for key, value in inner.items():
                        if isinstance(key, str) and isinstance(value, str | int | float):
                            keep(key, value, rel)
    for at, line in enumerate(text.splitlines(), 1):
        for pattern in (_HOLD_LINE, _HOLD_TABLE):
            match = pattern.match(line)
            if match:
                keep(match.group(1), match.group(2), f"{rel}:{at}")
                break
    return found


def _holds_in_tree(root: Path) -> tuple[dict[str, tuple[str, str]], str]:
    """`(holds, conflict)` read from every document in the context checkout at `root`: each value
    with its `path:line`, or the sentence refusing two documents that disagree."""
    found: dict[str, list[tuple[str, str]]] = {}
    files = sorted(
        (p for p in root.rglob("*")
         if p.is_file() and ".git" not in p.parts and p.suffix.lower() in _HOLD_EXTENSIONS),
        key=lambda p: p.relative_to(root).as_posix())[:_HOLD_FILES]
    for path in files:
        try:
            if path.stat().st_size > 1_000_000:
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        rel = path.relative_to(root).as_posix()
        for key, (value, where) in _holds_in_document(rel, text).items():
            found.setdefault(key, []).append((value, where))
    out: dict[str, tuple[str, str]] = {}
    for key in _HOLDS:
        rows = found.get(key) or []
        if not rows:
            continue
        shapes = {" ".join(v.split()).casefold() for v, _ in rows}
        if len(shapes) > 1:
            shown = "; ".join(f"{v!r} at {where}" for v, where in rows[:4])
            return out, (f"the product's context documents disagree about {key}: {shown} — "
                         f"nothing was created; keep the one that is true")
        out[key] = rows[0]
    return out, ""


def _holds_from_context(project) -> tuple[dict[str, tuple[str, str]], str]:
    """What the product's context says its code repository is to hold, if any document does."""
    try:
        from beeverforge.product.loader import load_product_context

        ctx = load_product_context(project)
    except Exception as exc:  # noqa: BLE001 — no readable context is no declaration, said
        log.info("could not read %s's context for what its repository holds (%s)",
                 getattr(project, "name", "?"), str(exc)[:160])
        return {}, ""
    root = Path(getattr(ctx, "docs_path", "") or "")
    if not str(root) or not root.is_dir():
        return {}, ""
    return _holds_in_tree(root)


def _creation_holds(project, *, language: str, framework: str, build: str
                    ) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """`(holds, sources, missing)` — each named by the person, else read from a context document.
    A document and a name that disagree are refused rather than one silently winning."""
    named = {"language": language, "framework": framework, "build": build}
    values: dict[str, str] = {}
    sources: dict[str, str] = {}
    from_context: dict[str, tuple[str, str]] = {}
    from_context, conflict = _holds_from_context(project)
    if conflict:
        raise Refused(CONFLICT, conflict)
    for key in _HOLDS:
        said = _clean_hold(named[key])
        if said:
            values[key] = said
            sources[key] = "named by the person"
            if key in from_context and " ".join(from_context[key][0].split()).casefold() != \
                    " ".join(said.split()).casefold():
                raise Refused(CONFLICT, f"the context document says {key} is "
                                        f"{from_context[key][0]!r} at {from_context[key][1]} and "
                                        f"the caller named {said!r} — nothing was created; keep "
                                        f"the one that is true")
        elif key in from_context:
            values[key], sources[key] = from_context[key]
    missing = [key for key in _HOLDS if key not in values]
    return values, sources, missing


def _source_entry(project) -> str:
    from beeverforge.product.config import _source_repo

    return _source_repo(project)


def _same_repository(project, kind: str, ref: str) -> bool:
    """Whether `ref` names the code repository the project already has."""
    from beeverforge import doors
    from beeverforge.product.config import normalize_repo

    held = str(getattr(project, "repo_path", "") or "").strip()
    if kind == "local":
        try:
            return Path(held).expanduser().resolve() == Path(ref).expanduser().resolve()
        except OSError:
            return held == ref
    wanted = normalize_repo(ref)
    if kind == "github":
        if "://" in ref or ref.startswith("git@"):
            wanted = normalize_repo(doors.infer_repo(ref))
        elif "/" not in ref:
            owner = normalize_repo(str(getattr(getattr(project, "product", None), "docs_repo",
                                               "") or ""))
            owner = owner.split("/")[0] if "/" in owner else owner
            wanted = normalize_repo(f"{owner}/{ref}") if owner else ""
        for candidate in (held, _source_entry(project)):
            got = normalize_repo(candidate)
            if "://" in candidate or candidate.startswith("git@"):
                got = normalize_repo(doors.infer_repo(candidate))
            if got and wanted and got == wanted:
                return True
        return False
    leaf = wanted.rpartition("/")[2] if wanted else ""
    for candidate in (held, _source_entry(project)):
        norm = normalize_repo(candidate)
        if norm and leaf and (norm == wanted or norm.rpartition("/")[2] == leaf):
            return True
    return False


def _creation_target(project, kind: str, ref: str) -> tuple[str, str]:
    """`(leaf, label)` the forge is asked to create. The organisation is the context's, never
    the caller's: an address in another organisation is refused before anything is made."""
    from beeverforge import doors
    from beeverforge.product.config import normalize_repo

    if kind == "local":
        path = Path(ref).expanduser()
        return str(path), str(path)
    docs_repo = str(getattr(getattr(project, "product", None), "docs_repo", "") or "").strip()
    if kind == "github":
        context = doors.infer_repo(docs_repo) if ("://" in docs_repo or
                                                   docs_repo.startswith("git@")) else docs_repo
        context = normalize_repo(context)
        owner = context.split("/")[0] if "/" in context else context
        raw = ref.strip()
        if "://" in raw or raw.startswith("git@"):
            coordinate = doors.infer_repo(raw)
        elif "/" in raw.strip("/"):
            coordinate = raw.strip("/")
        else:
            coordinate = f"{owner}/{raw.strip('/')}" if owner else raw.strip("/")
        coordinate = normalize_repo(coordinate)
        if not coordinate or len(coordinate.split("/")) != 2:
            raise Refused(INVALID, f"{ref!r} is not a repository reference — name the repository "
                                   f"as `owner/name` or by its clone URL")
        if owner and coordinate.split("/")[0] != owner:
            raise Refused(INVALID, f"{coordinate} is not in {owner}, the organisation the "
                                   f"product's context repository {docs_repo} lives in — a first "
                                   f"source is created there, never in another organisation")
        return coordinate.split("/")[-1], coordinate
    if kind == "azure_devops":
        org, ado_project, leaf = doors.ado_coordinates(ref)
        options = dict(getattr(getattr(project, "forge", None), "options", None) or {})
        mine_org = str(options.get("organization") or "").strip()
        mine_project = str(options.get("project") or "").strip()
        if ref.strip().startswith("http") or ref.strip().startswith("git@"):
            if not (org and ado_project and leaf):
                raise Refused(INVALID, f"{ref!r} carries no organisation, project and repository")
            if mine_org and org.lower() != mine_org.lower():
                raise Refused(INVALID, f"{ref!r} is in another organisation ({org}) — a first "
                                       f"source is created in {mine_org}")
            if mine_project and ado_project.lower() != mine_project.lower():
                from beeverforge import plugins
                from beeverforge.adapters.forge.registry import forge_row

                named = plugins.display_name(forge_row(project), "")
                where = f"the {named} project" if named else "the project"
                raise Refused(INVALID, f"{ref!r} is in {where} {ado_project}, not {mine_project}, "
                                       f"where this product's context lives")
            return leaf, f"{ado_project}/{leaf}"
        raw = ref.strip().strip("/")
        if "/" in raw:
            project_part, _, name_part = raw.rpartition("/")
            if mine_project and project_part.lower() != mine_project.lower():
                raise Refused(INVALID, f"{raw!r} names the project {project_part}, not "
                                       f"{mine_project}, where this product's context lives")
            raw = name_part
        return raw, f"{mine_project}/{raw}" if mine_project else raw
    raw = ref.strip().strip("/").split("/")[-1]
    return raw, raw


def _creation_forge(project, kind: str, docs_repo: str):
    """The project's forge, pointed at the context repository for the creation it owns: the
    organisation comes from there, never from a caller's free text."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.contracts.forge_capabilities import can
    from beeverforge.product.onboard import _context_token

    view = project.model_copy(deep=True)
    axis = getattr(view, "forge", None) or getattr(view, "tracker", None)
    if axis is not None:
        view.forge = axis.model_copy(update={"repo": docs_repo})
    forge = build_forge(view, token=_context_token(project))
    if not can(forge, "create_repository"):
        raise Refused(INVALID, f"this deployment's forge ({type(forge).__name__}) cannot create a "
                               f"repository — create {docs_repo.split('/')[0]}'s code repository "
                               f"itself and give it as the first source "
                               f"(`beeverforge product first-source "
                               f"{getattr(project, 'name', '<project>')} <repository>`)")
    return forge


def _create_local_repository(path: str, template: str) -> tuple[str, bool]:
    """Make an empty repository at `path` on this machine, or find the one an earlier run made.
    `(path, created)`. RAISES `Refused` when the path exists and is not a repository of its own."""
    import shutil

    from beeverforge import gitowner

    where = Path(path).expanduser()
    if where.exists():
        if gitowner.is_repository(where):
            return str(where), False
        if not (where.is_dir() and not any(where.iterdir())):
            raise Refused(CONFLICT, f"{where} already exists and is not a git repository — "
                                    f"nothing was created; choose another path or move what is "
                                    f"there")
    if template:
        source = Path(template).expanduser()
        if not source.is_dir():
            raise Refused(INVALID, f"this machine's local forge cannot create from the template "
                                   f"{template!r} — it is not a directory here; create the "
                                   f"repository without `template` or name a local directory")
        shutil.copytree(source, where, ignore=shutil.ignore_patterns(".git"),
                        dirs_exist_ok=True)
    elif not where.exists():
        where.mkdir(parents=True, exist_ok=True)
    made = subprocess.run(gitpin.argv(["init", "-q", "-b", "main", str(where)]),
                          capture_output=True, text=True, timeout=_GIT_TIMEOUT, check=False)
    if made.returncode != 0:
        raise Refused(UNAVAILABLE, f"{where} could not be made a git repository: "
                                   f"{(made.stderr or made.stdout or '').strip()[-200:]}")
    if template:
        from beeverforge.credentials import bot_identity

        bot = bot_identity()
        ident = ["-c", f"user.name={bot.name}", "-c", f"user.email={bot.email}"]
        for args in (["add", "-A"],
                     ["commit", "-qm", f"{where.name}: from the template {template}"]):
            done = subprocess.run(gitpin.argv([*ident, "-C", str(where), *args]),
                                  capture_output=True, text=True, timeout=_GIT_TIMEOUT,
                                  check=False)
            if done.returncode != 0:
                raise Refused(UNAVAILABLE, f"the template could not be committed at {where}: "
                                           f"{(done.stderr or done.stdout or '').strip()[-200:]}")
    return str(where), True


@dataclass(frozen=True)
class _Planned:
    """A first source's creation planned, and the forge to carry it out when the plan is made."""

    plan: dict[str, object]
    project: object
    kind: str
    docs_repo: str
    leaf: str
    label: str
    template: str
    holds: dict[str, str]
    hold_sources: dict[str, str]
    forge: object | None = None
    existing: bool = False


def _plan_first_source(name: str, ref: str, *, template: str = "", language: str = "",
                       framework: str = "", build: str = "") -> _Planned:
    """What creating `name`'s first code repository would make — which repository, where and from
    what — validating every refusal before anything can be created. RAISES `Refused`."""
    from beeverforge.contracts.project import before_its_code
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    project = registry.get(name)
    forge_axis = getattr(project, "forge", None) or project.tracker
    kind = (getattr(forge_axis, "kind", "") or "github").strip().lower()
    ref = (ref or "").strip()
    if not ref:
        raise Refused(INVALID, f"name {name}'s code repository — the repository to create, as "
                               f"its forge names it or a path on this machine")
    if ref.startswith("-"):
        raise Refused(INVALID, f"a repository is named `owner/name` or a path, not {ref!r}")
    from beeverforge import doors

    try:
        foreign = doors.foreign_host(ref, provider=kind)
    except ValueError:
        foreign = ref
    if foreign:
        raise Refused(INVALID, f"{ref!r} belongs to another forge — {kind} is the forge that "
                               f"{name}'s context repository is read through, and its code is "
                               f"created on the same forge so one credential reads both")
    if not before_its_code(project):
        if not _same_repository(project, kind, ref):
            raise Refused(CONFLICT, f"{name} already has its code repository "
                                    f"({project.repo_path}) — a first source is given once; "
                                    f"another repository of the product is listed with "
                                    f"`beeverforge product init {name} --source <repository>`")
        docs_repo = str(getattr(getattr(project, "product", None), "docs_repo", "") or "")
        entry = _source_entry(project) or project.repo_path
        plan: dict[str, object] = {
            "project": name, "repository": entry, "where": project.repo_path, "kind": kind,
            "template": "", "empty": True, "holds": {}, "sources": {}, "missing": [],
            "existing": True,
        }
        return _Planned(plan=plan, project=project, kind=kind, docs_repo=docs_repo,
                        leaf=entry.split("/")[-1], label=entry, template="", holds={},
                        hold_sources={}, existing=True)

    docs_repo = str(getattr(getattr(project, "product", None), "docs_repo", "") or "").strip()
    holds, hold_sources, missing = _creation_holds(
        project, language=str(language or ""), framework=str(framework or ""),
        build=str(build or ""))
    if missing:
        raise Refused(INVALID, f"nothing was created: the product's context has no document that "
                               f"says what {name}'s repository is to hold, and nothing is guessed "
                               f"— name {', '.join(missing)} (and the rest of language, framework "
                               f"and build if no document says it)")
    leaf, label = _creation_target(project, kind, ref)
    template = (template or "").strip()
    if template and (template.startswith("-") or any(ch.isspace() for ch in template) or (
            kind != "local" and "/" not in template)):
        raise Refused(INVALID, f"a template repository is named `owner/name`, not {template!r} — "
                               f"nothing was created")
    forge = None
    if kind == "local":
        from beeverforge import gitowner

        where = label
        target = Path(where)
        if target.exists() and not gitowner.is_repository(target) and not (
                target.is_dir() and not any(target.iterdir())):
            raise Refused(CONFLICT, f"{target} already exists and is not a git repository — "
                                    f"nothing was created; choose another path or move what is "
                                    f"there")
        if template and not Path(template).expanduser().is_dir():
            raise Refused(INVALID, f"this machine's local forge cannot create from the template "
                                   f"{template!r} — it is not a directory here; create the "
                                   f"repository without `template` or name a local directory")
    else:
        forge = _creation_forge(project, kind, docs_repo)
        try:
            where = forge.clone_url(label, token=None)
        except (RuntimeError, ValueError) as exc:
            raise Refused(INVALID, f"{label!r} has no clone URL on {kind}: {exc} — nothing was "
                                   f"created") from None
    plan = {
        "project": name, "repository": label, "where": where, "kind": kind,
        "template": template, "empty": not template, "holds": dict(holds),
        "sources": dict(hold_sources), "missing": [], "language": holds["language"],
        "framework": holds["framework"], "build": holds["build"], "existing": False,
    }
    # WHAT `first_source` WOULD REFUSE IS REFUSED NOW: after the repository exists is too late
    _, _, would_be, entry, _, _ = _first_source_row(name, where, awaiting_box_proof=True)
    _list_in_context(project, would_be, entry, write=False)
    return _Planned(plan=plan, project=project, kind=kind, docs_repo=docs_repo, leaf=leaf,
                    label=label, template=template, holds=dict(holds),
                    hold_sources=dict(hold_sources), forge=forge)


def _sourced_from_plan(planned: _Planned) -> Sourced:
    """The outcome a plan reports without writing anything."""
    if planned.existing:
        project = planned.project
        return Sourced(project=planned.plan["project"], repo_path=project.repo_path,
                       entry=_source_entry(project), docs_repo=planned.docs_repo,
                       listed_now=False, waiting=_waiting(project), created=False, found=True,
                       template="", holds={}, hold_sources={}, plan=dict(planned.plan))
    return Sourced(project=str(planned.plan["project"]), repo_path=str(planned.plan["where"]),
                   entry=planned.label, docs_repo=planned.docs_repo, listed_now=False,
                   waiting=(), created=False, found=False, template=planned.template,
                   holds=dict(planned.holds), hold_sources=dict(planned.hold_sources),
                   plan=dict(planned.plan))


def plan_first_source(name: str, ref: str, *, template: str = "", language: str = "",
                      framework: str = "", build: str = "") -> Sourced:
    """The dry run of `create_first_source`: the plan of which repository would be made, where,
    and from what, and nothing is made. RAISES `Refused` for what creation would refuse."""
    return _sourced_from_plan(
        _plan_first_source(name, ref, template=template, language=language, framework=framework,
                          build=build))


def create_first_source(name: str, ref: str, *, token_env: str = "", board_owner: str = "",
                        board_number: str = "", template: str = "", language: str = "",
                        framework: str = "", build: str = "") -> Sourced:
    """`product_first_source` with `create` and the person's `yes`: make the code repository in
    the product's forge organisation when it does not exist — empty, or from the template the
    person names — then give it to the product through `first_source`.

    WHAT IT IS TO HOLD IS READ, NOT GUESSED: a document in the product's context that says its
    language, framework and build is read; where none does, the person names what is missing.
    The plan answering it is built by `_plan_first_source` before the repository is made and
    returned with the outcome. A second run finds the repository and says so; a credential that
    may not create it is refused by name with nothing written."""
    planned = _plan_first_source(name, ref, template=template, language=language,
                                framework=framework, build=build)
    if planned.existing:
        return _sourced_from_plan(planned)
    kind, template, plan = planned.kind, planned.template, planned.plan
    if kind == "local":
        target_ref, created = _create_local_repository(planned.leaf, template)
        found = not created
    else:
        forge = planned.forge
        try:
            if template:
                full, created = forge.create_repository(
                    name=planned.leaf, template=template,
                    description=f"{name}'s code repository, created by BeeverForge.")
            else:
                full, created = forge.create_repository(
                    name=planned.leaf,
                    description=f"{name}'s code repository, created by BeeverForge.")
        except (RuntimeError, ValueError) as exc:
            from beeverforge.runtime.failure_evidence import scrubbed

            said = scrubbed(gitpin.without_pin(str(exc)))[:_FORGE_REFUSAL_CHARS]
            if "product declare" in said:
                said = said.split("Or create the repository yourself", 1)[0].rstrip(" .")
            raise Refused(UNAVAILABLE, f"{name}'s code repository could not be created in the "
                                       f"{kind} organisation: {said} — create it yourself and give "
                                       f"it as the first source (`beeverforge product first-source "
                                       f"{name} <repository>`), or grant the credential permission "
                                       f"to create repositories there. Nothing was written") \
                from None
        found = not created
        plan["repository"] = full
        target_ref = forge.clone_url(full, token=None)
        plan["where"] = target_ref
    made = first_source(name, target_ref, token_env=token_env, board_owner=board_owner,
                        board_number=board_number, awaiting_box_proof=True)
    return Sourced(project=made.project, repo_path=made.repo_path, entry=made.entry,
                   docs_repo=made.docs_repo, listed_now=made.listed_now, waiting=made.waiting,
                   created=created, found=found, template=template, holds=dict(planned.holds),
                   hold_sources=dict(planned.hold_sources), plan=plan)


def onboarding_missing_step(project) -> str:
    """The onboarding step a product created through `product_first_source create` still waits
    for, or `""` when its box is proven (`product_first_source`'s own flag keeps every other
    project exactly as it was)."""
    cfg = getattr(project, "product", None)
    if not getattr(cfg, "awaiting_box_proof", False):
        return ""
    from beeverforge import box_prove

    proof = box_prove.load(getattr(project, "name", "?") or "?")
    if proof is not None and proof.ok and not proof.stale:
        return ""
    raw = str(getattr(project, "repo_path", "") or "").strip()
    if not raw:
        return "box proof"
    from beeverforge import namespace
    from beeverforge.factory import looks_like_a_clone_url, resolve_repo_path

    hosted = looks_like_a_clone_url(raw)
    try:
        # A hosted repository is read through the worker's cached checkout of its default branch
        root = resolve_repo_path(project) if hosted else Path(raw).expanduser()
        manifest = namespace.resolve(root, project.manifest_path,
                                     project=getattr(project, "name", ""))
        if not manifest.is_file():
            return "manifest"
    except Exception as exc:  # noqa: BLE001 — a local manifest nobody can read is the missing step
        log.info("could not read %s's manifest to see whether onboarding put it there (%s)",
                 getattr(project, "name", "?"), str(exc)[:160])
        # an unfetched repository says nothing about its manifest
        return "box proof" if hosted else "manifest"
    return "box proof"


def breakdown_wait(project, number: int, language: str | None = None) -> str:
    """The sentence every door into a breakdown says while it may not start: the code has not
    started (before its source), or its onboarding's box is not proven yet — naming the missing
    step — and `""` when it may start."""
    from beeverforge.contracts.project import before_its_code
    from beeverforge.product.voice import breakdown_waits_for_code, breakdown_waits_for_onboarding

    if before_its_code(project):
        return breakdown_waits_for_code(number=number, language=language)
    step = onboarding_missing_step(project)
    if step:
        return breakdown_waits_for_onboarding(number=number, step=step, language=language)
    return ""
