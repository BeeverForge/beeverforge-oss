"""Construction of the orchestrator's runners from a registered project.

Extracted from the CLI so the SAME wiring builds a JobRunner / PromotionRunner
whether the trigger is `beeverforge run` on the command line or a Temporal activity in
the durable runtime (ADR-0001 D-16). Adapters and credentials are assembled from
the project's manifest + the process environment, once, here.
"""

from __future__ import annotations

import logging
import os
import re
import shlex
import shutil
import stat
from pathlib import Path

log = logging.getLogger("beeverforge.factory")

#: Box knobs EVERY box applies, so they are never "ignored" whatever the deployment runs.
#: `extra_env`: the container passes the names through `docker -e`, the worktree spares them from
#: its credential scrub, and both are real. `guidelines`: the container mounts that directory
#: read-only and the worktree already has it — the box is the host — so neither ignores it, and a
#: warning naming it would send an operator to fix what works (#318, review of #328).
#: `setup_credential`: each box hands it to `setup:` and looks for it afterwards (#570).
_EVERY_BOX_HONOURS = frozenset({"extra_env", "guidelines", "setup_credential"})


def _warn_if_a_pause_will_cost_a_second_pass(project, sandbox: str) -> None:
    """Say, ONCE and where the box is chosen, that this box cannot carry a paused session.

    `BoxTraits.transfers_state` is the pre-flight form of a question the operator otherwise only
    gets answered by a bill: a box that cannot hand its harness state over resumes COLD after a
    rate-limit pause — it replans, re-implements and spends a second agent pass on work already
    done. The trait exists so that is knowable BEFORE the pause, which means something has to ask
    it; a declaration nobody consults is this repository's signature defect wearing a contract."""
    from beeverforge.adapters.sandbox.registry import box_traits

    try:
        if box_traits(sandbox).transfers_state:
            return
    except ValueError:
        return  # an unknown box is the box registry's error to report, with its own list
    log.warning(
        "project %r runs in the %r box, which cannot carry a paused agent session — if the "
        "harness hits its usage limit mid-job, the resumed run starts cold (it replans and "
        "re-implements, spending a second agent pass on work already done)",
        getattr(project, "name", "?"), sandbox,
    )


def _warn_unhonoured_knobs(project, sandbox: str, knobs: dict) -> None:
    """Say so when the registry declares box knobs the chosen box cannot apply.

    A WARNING, where `box.image` RAISES, and the asymmetry is the point: the image decides what
    code runs, so accepting one and running another is a lie about the work. These bound resources
    — a misconfiguration to correct, not a reason to stop a delivery. What is not acceptable is
    silence: a `network:` nobody applies means an egress restriction somebody believes is in place
    is not."""
    from beeverforge.adapters.sandbox.registry import box_traits

    try:
        if box_traits(sandbox).honours_image:
            return
    except ValueError:
        return  # an unknown box is the box registry's error to report, with its own list

    # `extra_env` is honoured by EVERY box, so it must never appear in this list. It used to be
    # container-only, and when the worktree learned it (the judging roles run there, and a Bedrock
    # deployment's credential arrives through it) this warning kept naming it — telling an operator
    # their credential was "IGNORED" at the exact moment it was being passed. A warning that is
    # wrong in the reassuring direction is a bug; one that is wrong in the alarming direction sends
    # somebody to fix what already works.
    unhonoured = sorted(set(knobs) - _EVERY_BOX_HONOURS)
    if not unhonoured:
        return
    log.warning(
        "project %r declares box %s, but this deployment's box is %r, which applies none of them "
        "— they are IGNORED, so whatever they were meant to bound is not bounded",
        getattr(project, "name", "?"), ", ".join(f"`{k}`" for k in unhonoured), sandbox,
    )


#: A clone URL, in either shape git accepts: `scheme://host/path` or `user@host:path`.
_URL = re.compile(r"^[a-z][a-z0-9+.-]*://|^[^/\\]+@[^/\\]+:")


def looks_like_a_clone_url(repo_path: str) -> bool:
    """Whether this is something to FETCH rather than a directory to read.

    A local path that happens to point at a git directory is still a path — `/srv/acme.git` is not
    fetched. Only a URL is."""
    return bool(_URL.search((repo_path or "").strip()))


def resolve_repo_path(project, *, token: str | None = None, cache_key: str | None = None,
                      ref: str = "") -> Path:
    """The DIRECTORY this project's code is in, fetching it if all we have is a URL (#65).

    `beeverforge project add --help` says "Local path or clone URL", and only the first half was
    implemented: the URL was handed to `Path()`, which collapsed `https://` to `https:/`, and the
    platform then reported *"your repository has no manifest at
    https:/github.com/o/n.git/.sdlc/project.yaml"* — blaming the client for looking in the wrong
    place ourselves.

    It matters beyond the message. `ContainerSandbox.prepare` builds its workspace with
    `git clone --local <repo_path>`, which needs a real directory. On a laptop the operator already
    has a checkout and on Fargate the task clones before starting, so the gap was invisible in both
    deployments that existed — and total in the one we hand a company, where nothing clones and the
    stack comes up healthy and cannot run a ticket.

    `RepoCache` does the fetching: a stable path across calls, content replaced by atomic swap so a
    reader is never pulled out from under — nor a job whose worktree the box added to it, which
    holds the swap until it is removed — and never raising. It was built for the product module's
    documentation repository, which is the same problem.

    RAISES when a URL cannot be fetched, rather than returning the cache's `None`. A None reaching
    `git clone --local` is the mangled-path failure again one layer down; a sentence naming the
    reference is what somebody can act on.

    THE CREDENTIAL IS A DEPLOYMENT FACT, so an unset `token` resolves this installation's own
    rather than fetching anonymously. `load_manifest` calls this with no token — it is reached from
    `doctor`, `conformance` and the panel, none of which hold one — and a private repository would
    otherwise fail there with a permissions error while `build_runner` succeeded, which is the
    worst kind of inconsistency to debug. An explicit token still wins, so the job path passes the
    one it already minted instead of paying for a second.
    """
    raw = (project.repo_path or "").strip()
    # NO CODE IS NOT THE CURRENT DIRECTORY (#992). A product that started before its code has no
    # `repo_path`, and `Path("")` is `.` — every caller below would read whatever directory the
    # process stands in as the project's code. Refused here, where every reader of the code
    # passes, with the way through.
    from beeverforge.contracts.project import NoCodeYet, before_its_code

    if before_its_code(project):
        raise NoCodeYet(getattr(project, "name", "") or "the project")
    if not looks_like_a_clone_url(raw):
        local = Path(raw).expanduser()
        # A REF ON A LOCAL PATH USED TO BE SILENTLY IGNORED, and that is the one thing this
        # function must never do (review of #119). Returning the working tree here answers a
        # question nobody asked: the caller wanted `ref`, got whatever branch happens to be
        # checked out, and `box prove --ref` then printed "measured on 'x'" about a proof of
        # something else — confidently wrong about the single fact the flag exists to establish,
        # which is the defect #113 is about one command over.
        #
        # It is the COMMON shape, not an edge: every project `beeverforge project init myapp
        # <path>` creates is registered by path (ADR-0049), and that door is the centre of the
        # product.
        return _worktree_at(local, ref, cache_key or project.name) if ref else local
    if token is None:
        from beeverforge.credentials import deployment_forge_token, forge_token_for

        # `deployment_forge_token`, NOT `github_app_token_from_env` (#162). The fallback is "what
        # can this DEPLOYMENT mint for this project's forge", and the answer for a non-GitHub axis
        # is nothing — a token from the wrong system is worse than none, because it fails as a 401
        # that reads like a revoked credential rather than as a missing one.
        token = forge_token_for(project) or deployment_forge_token(project)

    from beeverforge.loader import load_manifest_base_branch
    from beeverforge.runtime.repo_cache import RepoCache

    # `cache_key` because one PROJECT can own several repositories (C-18): a card qualified with
    # `owner/name#n` is worked against that repo, and two repositories sharing one checkout key
    # would hand the second job the first one's tree — the same file names, the wrong code.
    # `default=""` — the repository's OWN default branch when the registry names none (#162). This
    # asked for `main` and a client on `master` could not be fetched at all: the clone named a
    # branch that does not exist and the error read as "it could not be fetched", which sent
    # somebody to check the URL and the credential.
    # `ref` OVERRIDES THE BASE BRANCH, and the caller owes a `cache_key` of its own when it uses
    # one. The manifest is BORN in a pull request — `onboard` is the only door that writes one for
    # a remote repository — so the first manifest a deployment ever owns is, by construction, on a
    # branch, and a proof that can only read the base branch cannot see it until the instant it is
    # already merged (#112). Syncing a branch under the DEFAULT key would replace the base
    # branch's checkout with it, which is the same hole from the other side.
    checkout = RepoCache().sync(cache_key or project.name, _authenticated(project, raw, token),
                                ref or load_manifest_base_branch(project, default=""))
    if (checkout is None and not ref and cache_key not in (None, "", project.name)
            and load_manifest_base_branch(project, default="")):
        # THE BASE THE REGISTRY NAMES IS THE PROJECT'S OWN REPOSITORY'S (C-18): another one of the
        # product may have no branch of that name, and is then read where it points
        checkout = RepoCache().sync(cache_key, _authenticated(project, raw, token), "")
    if checkout is None:
        raise RuntimeError(
            f"project {project.name!r} is registered as {raw!r} and it could not be fetched. "
            "Check the URL and the forge credential this deployment holds — the fetch happens on "
            "the WORKER, so a clone that works on your machine says nothing about it"
        )
    return checkout


def _worktree_at(repo: Path, ref: str, key: str) -> Path:
    """A second checkout of `ref` from a LOCAL repository, beside it and never inside it.

    `git worktree add` rather than a clone: it is cheap (no object copy), it is what git offers
    for exactly this, and it CANNOT disturb the tree the person is standing in — which matters
    more here than the speed, because the repository this reads may be the developer's own
    working copy with their uncommitted work in it.

    DETACHED, deliberately. `worktree add <path> <branch>` claims the branch and refuses when it
    is already checked out — which it usually is, since the obvious thing to measure is the branch
    you are on. A proof reads a tree; it never needs to own a ref.

    Refuses by name in the two ways this can fail, because both are a person's to fix and neither
    is guessable from a git error: the path is not a repository at all, and the ref is not here
    yet (a colleague's branch that was never fetched is the ordinary case, and `git fetch` is the
    answer — not something this function may do on somebody's behalf)."""
    from beeverforge import gitowner
    from beeverforge.runtime.repo_cache import default_root

    if not (repo / ".git").exists():
        raise RuntimeError(
            f"{repo} is not a git repository, so there is no {ref!r} to check out. `--ref` reads "
            f"a branch or tag out of the repository this project is registered as"
        )
    # AS THE REPOSITORY'S OWNER (#733), and a refusal raised as itself: read as root, git's
    # refusal of a person's repository was reported here as a ref that "is not in" it
    if _in_the_repository(repo, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"])[0]:
        raise RuntimeError(
            f"{ref!r} is not in {repo} — `git -C {repo} fetch` if it is a branch somebody else "
            f"pushed, or check the name. Nothing was changed"
        )

    # BESIDE THE URL CACHE, NOT IN IT. `RepoCache.sync` owns `root/<project>` and replaces it by
    # atomic swap; a worktree dropped in that namespace would be a directory it believes it may
    # discard. Its own prefix keeps the two apart for a reader as well as for the code. (A job's
    # worktree the box adds to a served checkout is marked, and holds the swap while it stands;
    # this measurement worktree is cut from a local repository and needs no mark.)
    dest = default_root() / "worktrees" / key
    dest.parent.mkdir(parents=True, exist_ok=True)
    # NOT OURS, NOT TOUCHED (#317, the defect #124 fixed for the box's `prepare`). The path is
    # fixed and reused, so whatever stands there is looked at before git is asked to change a
    # worktree: `exists()` follows a link, `worktree remove --force <link>` removes the tree the
    # link names, and `worktree add` checks out through it. A link (dangling too, so `is_symlink`
    # first) or a file is refused, and the person moves it.
    if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
        there = "a symbolic link" if dest.is_symlink() else "a file"
        raise RuntimeError(
            f"{dest} is {there}, not a checkout this made, so {ref!r} was not checked out there — "
            f"move it aside (`mv {shlex.quote(str(dest))} <a path of yours>`) and run again. "
            f"Nothing was changed"
        )
    if dest.exists():
        # Left by the previous measurement of this key. `worktree remove` unregisters it with git,
        # which a plain rmtree does not — and a stale registration makes the next `add` fail on a
        # path that is no longer there.
        _in_the_repository(repo, ["worktree", "remove", "--force", str(dest)])
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        if dest.exists() or dest.is_symlink():
            # `ignore_errors=True` says nothing when it fails, or when a link stands there now.
            raise RuntimeError(
                f"{dest} could not be removed to make way for {ref!r} and is still "
                f"{_what_stands_at(dest)} — remove or move it yourself "
                f"(`mv {shlex.quote(str(dest))} <a path of yours>`) and run again"
            )
        # A leftover git still lists but `remove` would not take (its `.git` gone: "validation
        # failed") was only rmtree'd, so its registration stands and `add` would refuse the path.
        # Now the directory is gone, this path's own `remove` drops it (the `else` branch's clear).
        _in_the_repository(repo, ["worktree", "remove", "--force", str(dest)])
    else:
        # The directory is gone but git may still list it (a cache wiped by hand), and `add`
        # refuses a path it still believes in. THIS path's registration is dropped, never a
        # blanket `worktree prune`: that drops every other registration whose directory is
        # momentarily missing, other people's included (see adapters/sandbox/worktree.py).
        _in_the_repository(repo, ["worktree", "remove", "--force", str(dest)])
    # THIS FUNCTION MAKES THE PATH ITSELF, RIGHT BEFORE THE ADD (the shape #124 / PR #312 settled).
    # The guard above reads the path once and git creates it only at the add; in between run a
    # `worktree remove` and an `rmtree`, so a link planted in that window was still checked out
    # through. `os.mkdir` never follows a final link and fails on anything at the path, and git
    # accepts the empty directory it makes. Not `makedirs(exist_ok=True)`: that follows a link to
    # a directory and calls it fine.
    try:
        os.mkdir(dest)
    except FileExistsError:
        raise RuntimeError(_appeared_at(dest, ref)) from None
    except OSError as exc:
        raise RuntimeError(
            f"could not make {dest} to check {ref!r} out into ({exc.strerror or exc}) — fix that "
            f"(permissions, free space, the directory above it) and run again"
        ) from exc
    # THE OWNER'S BEFORE GIT ADDS IT, as the local forge's rebase scratch is: git, run as the
    # owner, writes into it and registers it in the person's `.git/worktrees`
    gitowner.hand_to_the_owner_of(str(repo), str(dest))
    rc, out = _in_the_repository(repo, ["worktree", "add", "--detach", str(dest), ref])
    if rc != 0:
        # Only the empty directory made above, so a rerun is not blocked: `rmdir`, never
        # recursive, so whatever is in it now, or a link now at the path, stays.
        try:
            os.rmdir(dest)
        except OSError:
            pass
        raise RuntimeError(f"could not check {ref!r} out of {repo}: {out.strip()[:300]}")
    return dest


def _in_the_repository(repo: Path, args: list[str]) -> tuple[int, str]:
    """One git command in the local repository `repo`, as its owner where the platform is root
    (#733), with hooks off: `(code, what it printed)`. Raises `gitowner.Refused`. Where nothing
    is switched it is the call it was, through the repository cache's runner."""
    from beeverforge import gitowner, gitpin
    from beeverforge.runtime import repo_cache

    if not gitowner.is_switched(repo):
        return repo_cache._git(["-C", str(repo), *args])
    done = gitowner.run_git(repo, args, options=gitpin.HOOKLESS, timeout=repo_cache._GIT_TIMEOUT)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _appeared_at(dest: Path, ref: str) -> str:
    """The sentence for what `os.mkdir(dest)` met after the guard had read `dest` as free."""
    return (
        f"{dest} became {_what_stands_at(dest)} after it was read as free, so {ref!r} was not "
        f"checked out there — move it aside (`mv {shlex.quote(str(dest))} <a path of yours>`) "
        f"and run again"
    )


def _what_stands_at(path: Path) -> str:
    """What is at `path`, read with `lstat` so a link is named and never followed."""
    try:
        mode = os.lstat(path).st_mode
    except OSError as exc:
        return f"unreadable ({exc.strerror or exc})"
    if stat.S_ISLNK(mode):
        return "a symbolic link"
    if stat.S_ISDIR(mode):
        return "a directory"
    return "a file"


def _authenticated(project, url: str, token: str | None) -> str:
    """`url` carrying `token` if this project's forge owns the host — ASKED, not spelled (#162).

    WHAT THIS USED TO BE was a credential-forwarding primitive: it injected
    `x-access-token:<token>@` into ANY `https://` URL, on a neutral path, with one vendor's
    spelling. Two ways that goes wrong and both are reachable:

      · a project registered as GitHub whose `repo_path` names another host receives this
        deployment's App token there — and `project init` registers `kind="github"` for every URL
        that is not an Azure one, so a GitLab path arrives here labelled GitHub;
      · an Azure project got GitHub's spelling, which Azure accepts (it ignores the username), so
        the weld LOOKED correct on the second vendor while the credential resolution beside it was
        the thing actually at fault.

    THE TOKEN IS HANDED TO `build_forge`, NOT TO THE URL. Which credential ends up on it is the
    ADAPTER's decision — the Azure row refuses an ambient GitHub token outright — so a caller that
    passes the wrong axis's secret gets an unauthenticated URL rather than a wrapped leak.

    A FORGE WE CANNOT BUILD LEAVES THE URL ALONE rather than falling back to the old injection.
    `build_forge` raises on an unknown kind on purpose, and a registry row nobody implements must
    not be the one case that still forwards a credential to an arbitrary host.

    NO CALLER TOKEN IS NOT NO CREDENTIAL (#378). This returned the bare URL when the caller had no
    value, so the adapter was never asked. That held while every credential was a stored secret a
    caller could read. It stopped holding once a source became a PROVIDER the adapter mints from at
    each use — a CLI login, the machine's identity (#373) — which by design never comes back as a
    caller's value: a project registered by URL was then cloned anonymously while the doctor said
    the forge was reachable. `clone_url_for` already asked the adapter; this is now the same door.
    Both shipped adapters return the URL unchanged when they hold nothing, so a project with no
    credential anywhere still clones without one."""
    from beeverforge.adapters.forge.registry import build_forge

    try:
        return build_forge(project, token=token).authenticated_url(url)
    except Exception as exc:  # noqa: BLE001 — no forge is an unauthenticated URL, never a raise
        log.warning("no forge to authenticate %s with for %s (%s) — cloning without a credential",
                    url.split("://", 1)[-1].split("/")[0], getattr(project, "name", "?"),
                    str(exc)[:120])
        return url


_IMAGE_REFERENCE = re.compile(
    r"(?:[A-Za-z0-9.-]+:[0-9]+/)?[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*"
    r"(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?(?:@sha256:[0-9a-f]{64})?")


def image_refused(image: str) -> str:
    """Why `image` is not an image reference, or "" when it is (#569): `[host[:port]/]name[/name]
    [:tag][@sha256:digest]`. A value `docker run` would read as a flag or split on a space is
    refused here, where the setting is written."""
    if not _IMAGE_REFERENCE.fullmatch(image or ""):
        # the value is not repeated: a refusal reaches a response, a log and the audit (#665)
        return ("the value given is not an image reference — name[:tag] or "
                "host/name[:tag][@sha256:...], with no spaces")
    return ""


#: Optional, comma-separated: the registry namespaces a project's box image may be named from by an
#: action (`ghcr.io/acme`, `registry.local:5000`, `docker.io/library`). Unset: any.
BOX_IMAGE_NAMESPACES_ENV = "BEEVERFORGE_BOX_IMAGE_NAMESPACES"
_HUB_HOSTS = ("docker.io", "index.docker.io", "registry-1.docker.io")


def _host_and_path(name: str) -> tuple[str, tuple[str, ...]]:
    """`(registry, path components)` of a name by docker's own rule: the first part is a registry
    when it has a dot, a port or a capital, or is `localhost`; else the name is Docker Hub's."""
    first, _sep, rest = name.partition("/")
    if "." in first or ":" in first or first == "localhost" or first != first.lower():
        host, path = first.lower(), rest
    else:
        host, path = "docker.io", name
    return ("docker.io" if host in _HUB_HOSTS else host), tuple(p for p in path.split("/") if p)


def image_outside_namespaces(image: str) -> str:
    """Why this deployment does not let an action name `image`, or "" when it does (#665). The
    deployment's own default and a `--image` in the host's shell are not asked.

    WHOLE COMPONENTS, NEVER A TEXT PREFIX: the registry is compared as a host (with its port) and
    the path part by part, so `ghcr.io/acme` allows neither `ghcr.io/acme-evil/x` nor
    `ghcr.io.evil/acme/x`. The path is compared by case. The sentence never repeats the value."""
    listed = os.environ.get(BOX_IMAGE_NAMESPACES_ENV, "").strip()
    if not listed:
        return ""
    head, slash, last = image.split("@", 1)[0].rpartition("/")
    name = head + slash + last.split(":", 1)[0]
    host, path = _host_and_path(name) if slash else ("docker.io", (name,))
    if host == "docker.io" and len(path) == 1:
        path = ("library", *path)
    for entry in listed.split(","):
        if not (entry := entry.strip().rstrip("/")):
            continue
        allowed_host, allowed = _host_and_path(entry)
        if host == allowed_host and path[:len(allowed)] == allowed:
            return ""
    return (f"the image is outside the registry namespaces this deployment allows "
            f"(`{BOX_IMAGE_NAMESPACES_ENV}`) — name one inside them, or ask whoever owns the host "
            f"to add its namespace")


def resolve_box_image(project=None, *, explicit: str | None = None,
                      sandbox: str | None = None) -> str:
    """WHICH IMAGE the box runs — decided here and nowhere else (ADR-0037 D4).

    Most specific wins:

        `explicit`            an operator overriding for one run (`--image`)
        `project.box.image`   what this client's stack needs
        `BEEVERFORGE_SANDBOX_IMAGE`  a deployment-wide default
        `DEFAULT_BOX_IMAGE`   the framework's own

    THIS IS A BUG FIX BEFORE IT IS A FEATURE. The name was a literal in six places and
    `BEEVERFORGE_SANDBOX_IMAGE` — which `docker-compose.yml` sets — was read by none of them, so the
    OSS
    distribution ran an image different from the one it declared and no deployment could change the
    box at all. `io.py`'s own docstring names that defect (C-13, *"a configuration that looks
    configured and is ignored"*): it was fixed there for `BEEVERFORGE_SANDBOX` and left standing
    one line
    below for the image.

    BLANK IS NOT A CHOICE. An empty or whitespace value is somebody who started typing, not a
    request for the empty image; it falls through. Any other reading eventually runs
    `docker run ''`.

    A BOX THAT CANNOT HONOUR THE DECLARATION REFUSES IT, rather than ignoring it. `fargate` runs
    the whole job inside a task whose image is baked into the task definition; `worktree` has no
    image at all. Silently accepting `box.image` for either would recreate C-13 in the release that
    fixes it — and `worktree` is the CLI's default while both live deployments are fargate, so
    between them that covers nearly every run.

    THE QUESTION IS ASKED OF THE BOX, not of a vendor name. `BoxTraits.honours_image` exists so a
    new box cannot join the registry without answering it; the first version of this checked
    `sandbox == "fargate"` and therefore let `worktree` — the default — ignore the declaration in
    silence, which is the same defect the check was written to prevent.

    NEVER CALL THIS FROM A WORKFLOW BODY. It reads the environment, so it would replay differently
    on a worker started with different configuration — the rule `adapters/sandbox/registry.py`
    states. Resolve at launch, stamp the answer into the job input, and ask again in the activity
    of a pass that starts after the job waited (#694, `activities._image_of_the_pass`).
    """
    import os

    from beeverforge.adapters.sandbox.registry import DEFAULT_BOX_IMAGE, box_traits

    declared = (getattr(getattr(project, "box", None), "image", None) or "").strip()
    kind = (sandbox or "").strip().lower()
    if declared and kind:
        try:
            honours = box_traits(kind).honours_image
        except ValueError:
            # An unknown kind is the box registry's error to report, with its list of what IS
            # supported. Turning it into a confusing image error here would bury the real one.
            honours = True
        if not honours:
            raise ValueError(
                f"project {getattr(project, 'name', '?')!r} declares a box.image, but "
                f"this deployment's box is {kind!r}, which cannot honour it — so the declaration "
                "would be silently ignored. Use the 'container' box, or remove box.image "
                "(ADR-0037 D1; the cloud path is phase 2)."
            )

    for candidate in (explicit, declared, os.environ.get("BEEVERFORGE_SANDBOX_IMAGE")):
        if (candidate or "").strip():
            return candidate.strip()
    return DEFAULT_BOX_IMAGE


def github_app_token_from_env() -> str | None:
    """Auto-mint a GitHub App installation token from env vars, if all present.

    ONE FOR A WHOLE RUN OF THE DOCTOR, a new one at each call anywhere else (`sign_in`)."""
    from beeverforge.credentials import app_id, app_installation_id, app_private_key

    aid, key, inst = app_id(), app_private_key(), app_installation_id()
    if not (aid and key and inst):
        return None
    from beeverforge.adapters.github_app import sign_in

    return sign_in(app_id=aid, private_key=key, installation_id=inst)[0]


def notifier_for_project(project=None):
    """A project's push channel (ADR-0015) — resolved by the notifier REGISTRY
    (`adapters/notify/registry.py`), which is where the rows, the declared deployment-wide
    fallback and the add-on lookup live since 2026-08-26. This name stays because the eight call
    sites that speak
    unprompted (impediment diagnosis, deploy outcomes, PR ready, prod approval) call it, and a
    composition root that knew Slack's env vars by heart was an if-chain no stranger could join."""
    from beeverforge.adapters.notify.registry import build_notifier

    return build_notifier(project)


def notifier_from_env():
    """Project-less callers: the declared fallback kind (`BEEVERFORGE_NOTIFIER_FALLBACK`, a row on
    the notifier axis) or Null. A channel's own routing needs a project's coordinates — use
    notifier_for_project(project)."""
    return notifier_for_project(None)


def _bot_token_provider():
    """A callable that mints/refreshes the GitHub App installation token on demand, or
    None if App creds aren't configured. Used so a job that outlives the ~1h token still
    authenticates its late push/PR (engineering.md #4)."""
    from beeverforge.credentials import app_id, app_installation_id, app_private_key

    aid, key, inst = app_id(), app_private_key(), app_installation_id()
    if not (aid and key and inst):
        return None
    from beeverforge.adapters.github_app import GitHubAppTokenProvider

    return GitHubAppTokenProvider(app_id=aid, private_key=key, installation_id=inst).token


def bot_token_provider_for(project, axis: str):
    """The re-minting provider this deployment holds for `project`'s `axis` VENDOR, or None — and
    None when that axis's own credential is REFUSED by the credential store (#822). The provider
    is the last step of the axis's resolution, and a refusal ends the resolution: every
    construction point that hands an adapter a provider when the project holds no token asks this
    (`tests/test_a_refused_credential_opens_no_door.py` holds each one to that).

    THE VENDOR'S OWN, NEVER THE GITHUB APP'S FOR EVERYBODY (#101, review of
    openfactory-core#1142). This returned `_bot_token_provider()`, the App minter, for any
    vendor: on a deployment with the App trio, the poller's queue scan, the worker's tracker and
    forge, the product role's board and the impediment sweep handed a Jira board or a
    `forge.gitlab` add-on a provider of `ghs_…` tokens (measured on openfactory-core#1142's second
    head with the minter stubbed). It now asks the axis vendor's credential row, as
    `build_runner` already did (`credentials.deployment_*_provider`): GitHub's row is the App
    minter, through this module's `_bot_token_provider`; a row that declares no provider gets
    None."""
    from beeverforge.credentials import deployment_forge_provider, deployment_tracker_provider

    row_s = deployment_tracker_provider if axis == "tracker" else deployment_forge_provider
    return row_s(project)


def provider_of_its_own(project, axis: str):
    """What `build_tracker` and `build_board` hand a row when their caller passed neither a token
    nor a provider: `bot_token_provider_for`, and None for a project that holds a token.

    A deployment whose identity is an App has no token in its environment, so a caller that built
    bare asked the forge with no credential and read the refusal as "no columns", or as a card
    that waited for nothing. Resolved in the builders, so that no caller can forget it. A refused
    credential answers None through `bot_token_provider_for`; a caller that passes its own token or
    provider is never asked about here."""
    from beeverforge.credentials import axis_answer_for

    if axis_answer_for(project, axis, announce=False).value:
        return None
    return bot_token_provider_for(project, axis)


def box_knobs(project) -> dict:
    """The knobs a box is built with for `project`: the registry's `box:` block, the image's pull
    credential, and the deployment's toolbox and operator guidelines.

    ONE FUNCTION FOR THE JOB'S BOX AND THE PROOF'S (#191). `build_runner` and
    `box_prove.box_probes` each built these by hand, and the proof's copy had fallen one knob
    behind: it never passed the image's pull credential (#742), so a proof of an image in a private
    registry pulled with no login while the job's box pulled with one. A proof taken in a box the
    job would not get proves the box nobody runs."""
    # And the registry's `box:` knobs are FORWARDED, not merely declarable. `BoxConfig` shipped with
    # network / cache_volume / cpus / memory and this call passed none of them — the same defect
    # D4 had just fixed for `image`, one field over, in the change that fixed it. Only the keys the
    # operator actually set are passed, so an absent block leaves every default exactly where it
    # was and no project that exists today moves.
    declared = getattr(project, "box", None)
    from beeverforge.adapters.sandbox import box_ca

    knobs = {
        key: value
        for key in ("network", "cache_volume", "cpus", "memory", "privileges")
        if (value := getattr(declared, key, None)) is not None
    }
    # `box.env` — the NAMES of variables this project's box may receive (harness via Bedrock or
    # a gateway, a client's scanner credentials). Forwarded like every other knob so a box that
    # cannot honour it says so instead of silently not passing what the operator declared.
    if declared_env := tuple(getattr(declared, "env", None) or ()):
        knobs["extra_env"] = declared_env
    # THE IMAGE'S PULL CREDENTIAL (#742): a reference, forwarded as one and resolved by the box at
    # the pull. A box that runs no image of its own says it is ignored, like every image knob.
    from beeverforge.adapters.sandbox.pull import pull_credential_of

    if (pull := pull_credential_of(declared)) is not None:
        knobs["pull_credential"] = pull
    # WHO READS THE PROJECT'S PACKAGE FEEDS: an identity named in the registry, minted by the worker
    # and handed as a value to the commands the framework runs (`credential/package_feeds.py`).
    if (named := getattr(declared, "feeds", None)) is not None:
        from beeverforge.adapters.credential.package_feeds import PackageFeeds, forge_identities

        knobs["feeds"] = PackageFeeds(named, forge_identities(project))
    # WHAT `setup:` ALONE IS HANDED (#570): the variable and who mints it, refused by name here
    # when this deployment's forge does not run as the machine's identity.
    from beeverforge.credentials import setup_credential_of

    if (lent := setup_credential_of(project)) is not None:
        knobs["setup_credential"] = lent
    # The harness toolbox (ADR-0037 D2) is a DEPLOYMENT fact, not a project one: it is the same
    # volume for every project on this worker, and a client has no business naming it. Absent →
    # the box mounts nothing and the harness has to be in the image, which is the pre-D2 world and
    # still what a local `beeverforge run` against a worktree does.
    if toolbox_volume := (os.environ.get("BEEVERFORGE_TOOLBOX_VOLUME") or "").strip():
        knobs["toolbox"] = toolbox_volume
    # THE OPERATOR'S GUIDELINES ARE A DEPLOYMENT FACT TOO, and they reach the box the same way the
    # toolbox does: read here, from the environment, never from a project (#318). A box that
    # isolates cannot see the host's filesystem, so without this the `reference/` tier would be
    # INDEXED and unopenable — an entry telling the agent to read a document that is not there,
    # which is worse than no entry (review of #328). The worktree box needs nothing: it is the
    # host, and it says so through the same capability.
    from beeverforge.orchestrator import operator_guidelines

    knobs.update(operator_guidelines.box_knobs())
    # AND SO ARE THE EXTRA ROOT CERTIFICATES its network needs the box to trust
    knobs.update(box_ca.knobs())
    return knobs


QUEUED_TRACKER_EFFECTS = "queued-tracker-effects.json"


def _tracker_scope(project) -> str:
    """The repository (or the tracker's coordinate) a project's tracker writes to: what a queued
    entry carries so only a tracker of the same repository applies it (#699, review of #708)."""
    tracker = getattr(project, "tracker", None)
    return str(getattr(tracker, "repo", "") or getattr(tracker, "project", "") or "")


def _home_repo(project) -> str:
    """The product's own repository — where a card with a bare ref lives (C-18's default).

    Read from the REGISTERED product, because a job's project is the card's view, whose forge is
    moved to the card's repository (`card_repo._runner_view`); an unregistered project is its own
    product, and its tracker, which no view moves, names it."""
    product = None
    try:
        from beeverforge.registry import ProjectRegistry

        product = ProjectRegistry().get(project.name)
    except Exception as exc:  # noqa: BLE001 — a view of an unregistered project is its own product
        log.debug("the product of %s is not registered (%s) — its tracker names its repository",
                  project.name, exc)
    if product is not None:
        forge = getattr(product, "forge", None)
        return str(getattr(forge, "repo", None)
                   or getattr(getattr(product, "tracker", None), "repo", "") or "")
    return str(getattr(getattr(project, "tracker", None), "repo", "") or "")


def _a_newer_move(project):
    """`superseded(entry)` for a queued tracker write (ADR-0055 D5, "never backwards"): the reason
    an entry must not be applied, read off the card's record — a move the door recorded after the
    entry was queued decided where the card is now (a delivery, a park, a person's stop).

    WHAT A MOVE SUPERSEDES is a write that would say the card is where it no longer is: a state,
    the ADD of a label (the working label, on a card nobody works any more), an assignee set
    that assigns the platform itself (a pickup's CLAIM, which says the same as that label), and
    an assignee set that does not carry the assignees it replaces, which nothing else can judge.
    WHAT IT DOES NOT (reviews of #708 at 1b19c23):
      - a comment: it is what was said, not where the card is;
      - the REMOVAL of a label: taking a label off a card that has stopped is not a move
        backwards;
      - an assignee set that hands the ticket to somebody else and carries the assignees it
        replaces (`before`), a HAND-BACK: the queue judges it by whether a person changed them
        meanwhile (`DeferringTracker._stale`).
    A parked job hands its ticket back and takes its working label off BEFORE the worker records
    the park, so both entries were older than the park, were dropped as superseded, and the bot
    stayed assigned to a card still labelled as being worked on. The door writes neither labels
    nor assignees: nothing else would have applied them.

    A CLAIM IS TOLD FROM A HAND-BACK BY WHOM IT ASSIGNS (review of #708 at 75e069d). A pickup
    reads the owner first, so its claim carries `before` too; exempted with the hand-backs, a
    claim whose job a person stopped (a stop hands nothing back) assigned the platform to the
    stopped card at the next drain. The tracker that QUEUES the set marks it (`claim` in the
    entry's payload), by the login the job assigns itself as (`BotIdentity.login`, handed to
    the tracker by `deferring_tracker`); with none, a job writes no assignees at all. It is
    not judged here, at the drain: the process that drains the file need not be told that login.
    WHAT THIS COSTS: any newer move drops the claim, also the move of a job that went on (its
    pull request opened, its question asked) before the queue was drained. The ticket then keeps
    the assignees it had. The claim is bookkeeping (the pickup's own words), and the owner a
    later hold hands the ticket back to is still read off those assignees.

    THE CARD IS THE ENTRY'S TICKET (review of #708 at 48ff615): bare for a card of the product's
    own repository, `owner/name#n` for one of another — the key the worker records the card under
    (`canonical_ref` of the job's ref). Read by the bare number, `acme/web#1` was judged by the
    record of `acme/api#1`.

    A deployment with no record store has no move to compare (`Unrecordable`): the entry is
    applied. A record that will not answer RAISES, and the queue drops the entry, logged: a guess
    that moves a card backwards is worse than a write that never lands."""
    from datetime import datetime

    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import record

    def superseded(entry: dict) -> str:
        kind, payload = entry.get("kind"), entry.get("payload") or {}
        if kind == "comment":
            return ""
        if kind == "label" and payload.get("op") == "remove":
            return ""
        if (kind == "assignees" and not payload.get("claim")
                and payload.get("before") is not None):
            return ""
        try:
            sink = record.keyed_sink()
        except record.Unrecordable:
            return ""
        card = canonical_ref(entry.get("ticket") or entry["ref"])
        moved = record.read(sink, project.name, card).latest_move
        if moved is None or not moved.ts:
            return ""
        when = datetime.fromisoformat(moved.ts).timestamp()
        if when > float(entry["queued_at"]):
            return f"the card moved since it was queued ({moved.event} at {moved.ts})"
        return ""

    return superseded


def deferring_tracker(project, tracker, *, clock=None, card: str = ""):
    """`tracker`, its writes queued past the forge's rate limit in the project's one queue file,
    under its tracker's scope and the card record's "never backwards" check (#699). `card` is the
    ref of the card a job's runner was built for: the job writes its bare id, and the queue keys it
    by the card's own repository."""
    import time

    from beeverforge.adapters.tracker.card_scoped import scoped_to_card
    from beeverforge.adapters.tracker.deferred import DeferringTracker
    from beeverforge.credentials import bot_identity
    from beeverforge.paths import project_log_dir

    if isinstance(tracker, DeferringTracker):
        return tracker
    queue = DeferringTracker(tracker, clock=clock or time.time,
                             path=project_log_dir(project) / QUEUED_TRACKER_EFFECTS,
                             scope=_tracker_scope(project), superseded=_a_newer_move(project),
                             card=card, home=_home_repo(project),
                             platform=bot_identity().login or "")
    # #725: the job writes its card's bare id, and a card of another repository is written in its
    # own, never in the default repository's card of the same number. The scope sits OUTSIDE the
    # queue: an entry records the qualified ref, so whoever drains it (the next job, the hourly
    # round, which has no card) writes the card's own repository
    return scoped_to_card(queue, card) if card else queue


def drain_queued_effects(project, *, tracker_for, clock=None) -> int:
    """Apply what the project's queue holds whose reset has passed, with the project's tracker
    (`tracker_for(project)`); how many were applied.

    THE WORKER'S DRAIN (review of #708): a job's last comment and its hand-back are queued, the
    job ends, and a project with no next job applied nothing, ever. The hourly round calls this,
    so the queue is applied within the hour after the reset whoever runs next. Every card's job
    writes through the product's tracker, which no view moves (C-18), so one tracker applies
    every card's entries. An entry of another tracker coordinate (the product's tracker was
    re-pointed since) is the tracker of that coordinate's to apply, and is left to it."""
    from beeverforge.adapters.tracker.deferred import read_queue
    from beeverforge.paths import project_log_dir

    path = project_log_dir(project) / QUEUED_TRACKER_EFFECTS
    if not read_queue(path):
        return 0
    return deferring_tracker(project, tracker_for(project), clock=clock).flush()


def build_runner(project, issue: str, *, sandbox: str, image: str, review: bool, events=None,
                 repo_key: str | None = None, change: int = 0, branch_id: str = "",
                 branch_prefix: str = "", stop=None, merge_watch: bool = True):
    """Assemble a JobRunner for one ticket: tracker + forge + agent + sandbox +
    reviewer + manifest + bot identity, credentials from env. `events` overrides the
    default journal (e.g. a Tee that also streams to stdout in a Fargate task).

    `repo_key` NAMES WHICH OF THE PROJECT'S REPOSITORIES this run works in (C-18). One product can
    own several — a card qualified `owner/name#n` is worked against its own — and two of them must
    share neither a checkout nor a container name. Absent → the project's name, which is what every
    single-repo project has always used, so nothing moves for them.

    `change` is which change of the card the runner builds (#448 slice 4, `JobRunner.change`) —
    the branch's name follows it, so every runner of one job must be handed the same number.

    `branch_id` is what names the branch when the card's ref alone does not
    (`card_repo.branch_id_of_a_job`, asked of the PROJECT: `project` here is the card's view, whose
    own repository is the card's). The same rule: every runner of one job is handed the same.

    `branch_prefix` is the other half of that name (#742, `JobParams.branch_prefix`), for the same
    reason the job's own and not read from the environment here; "" is the product's.

    `stop` is the job's `Stop`, which the runner and its box are told of (`JobRunner.hears`): the
    box then ends what each pass leaves running (#455). A driver that hands one ends the work when
    it is itself ended, because a stoppable box's commands leave the driver's process group."""
    from beeverforge.adapters.agent import build_executor, build_reviewer
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.adapters.sandbox.registry import build_sandbox, installed_box_traits
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.credentials import (
        axis_answer_for,
        bot_identity,
        deployment_forge_provider,
        deployment_forge_token,
        deployment_tracker_provider,
        stored_token_provider,
    )
    from beeverforge.loader import load_manifest
    from beeverforge.observability.registry import journal_for
    from beeverforge.orchestrator import JobRunner
    from beeverforge.paths import events_file, project_log_dir

    # RESOLVED, not assumed to be a directory. A registered clone URL is fetched here, once, so
    # every consumer below — the manifest reader, the box's `git clone --local`, the worktree root
    # — gets a real path instead of `https:/github.com/...` (#65).
    # EACH AXIS'S CREDENTIAL IS READ ONCE, HERE, and handed on (#236, engineering lesson 10): a
    # read of an add-on's store may be a network round trip, and this function asked each axis
    # twice and each provider twice more — 11 reads of the bot token per runner at the first cut
    # of #236, 5 on `main`, 2 now (`credentials.axis_answer_for`).
    forge_found = axis_answer_for(project, "forge")
    tracker_found = axis_answer_for(project, "tracker")
    forge_tok, tracker_tok = forge_found.value, tracker_found.value
    repo_path = resolve_repo_path(project, token=forge_tok
                                  or deployment_forge_token(project), cache_key=repo_key)
    # The REGISTRY decides which box — a ternary here meant any unknown kind silently produced a
    # worktree, which isolates the code state and nothing else. Untrusted work outside a sandbox,
    # from a typo (C-10).
    # `project=` so the box carries WHOSE it is. Without it the container is named from the branch
    # alone (`beeverforge/<issue>`), and issue numbers are per-repository — one deployment hosts N
    # projects, so two clients' ticket #12 were literally the same container name.
    #
    knobs = box_knobs(project)
    if knobs:
        _warn_unhonoured_knobs(project, sandbox, knobs)
    _warn_if_a_pause_will_cost_a_second_pass(project, sandbox)
    # `project=repo_key or name` for the same reason the checkout is keyed that way: the container
    # is named `beeverforge-<project>-<issue>`, and a multi-repo product's `-api#1` and `-web#1`
    # are two
    # different jobs that would otherwise ask docker for one name.
    sb = build_sandbox(sandbox, image=image, project=repo_key or project.name,
                       root=repo_path.parent / ".beeverforge-worktrees", **knobs)
    # THE PROVIDER IS THE AXIS VENDOR'S OWN, OR NONE. This was `prov = _bot_token_provider()` —
    # the GitHub App minter, re-minting during a long job (H3) — handed to BOTH axes for every
    # kind, so a third-party forge add-on with no credential of its own received a callable that
    # mints GitHub tokens, and only the shipped Azure and Jira rows knew to refuse it (measured
    # 2026-08-24). Each axis now asks the credential registry for ITS vendor's provider, which
    # is the App minter for the reference vendor and None for a vendor that declares none.
    # THE JOB'S WRITES SURVIVE THE FORGE'S RATE LIMIT (#699): queued and applied after its reset
    runner = JobRunner(
        project=project,  # ADR-0027: the gate needs to know whose board this is
        change=change,  # #448 slice 4: which change of the card — it names the branch
        branch_id=branch_id,
        branch_prefix=branch_prefix,  # #742: the prefix this job was started under
        # what the journal says the pass runs in: nothing, for a box that runs no image (#694)
        box_image=image if installed_box_traits(sandbox).honours_image else "",
        # the REGISTRY decides which provider — the factory composes a runner, it does not pick
        # a vendor (a client on Jira changes one registry value and nothing here)
        tracker=deferring_tracker(
            project,
            build_tracker(project, token=tracker_tok,
                          token_provider=(stored_token_provider(project, "tracker",
                                                                tracker_found)
                                          if tracker_tok
                                          else deployment_tracker_provider(project))),
            card=issue),  # the job writes its card's bare id: the queue keys it by the card
        # A TOKEN A ROTATING STORE ANSWERED IS READ AGAIN BEFORE IT EXPIRES (#236): with a stored
        # token this passed no provider, so the forge pushed for the whole job with the string
        # read here, and a job longer than the hour an installation token lives pushed with an
        # expired one. `stored_token_provider` is None for the environment and a PAT, as before.
        forge=build_forge(project, token=forge_tok,
                          token_provider=(stored_token_provider(project, "forge", forge_found)
                                          if forge_tok
                                          else deployment_forge_provider(project))),
        # WHICH harness writes the code is config, not an import (agent/registry.py)
        agent=build_executor(project, log_dir=project_log_dir(project)),
        sandbox=sb,
        manifest=load_manifest(project, repo_root=repo_path),
        repo_path=repo_path,
        # the reviewer is its OWN role: a project can review with a different
        # harness from the one that wrote the code, which is what makes the
        # prompt's "you did NOT write this code" structurally true.
        reviewer=build_reviewer(project) if review else None,
        events=events or journal_for(events_file(project, issue)),
        bot=bot_identity(),
        # THE PROJECT'S CHANNEL, not the project-less fallback. `notifier_from_env`'s own
        # docstring says it: "Slack routing needs a project's channel — use
        # notifier_for_project(project)" — and both builders called the other one with `project`
        # right there in scope. Everything these two runners escalate ("staging deploy/health
        # failed", "prod verification failed — rolling back", "awaiting a human's approval") went
        # to a NullNotifier and was dropped, silently, unless a global Telegram happened to be set.
        # The instruction was written down and not followed, in the file that wrote it.
        notifier=notifier_for_project(project),
        merge_watch=merge_watch,
    )
    # EVERY PASS OF A CARD IS BUILT HERE, so a ticket that runs without the map does so throughout
    from beeverforge.knowledge.experiment import standing_arm

    runner.assigned_arm = standing_arm(project, issue)
    if stop is not None:
        runner.hears(stop)
    return runner


def build_promotion_runner(project, issue: str, *, repo_key: str | None = None):
    """Assemble a PromotionRunner (post-merge: staging observe → prod release).

    `repo_key` NAMES WHICH OF THE PROJECT'S REPOSITORIES the promotion reads the manifest of (C-18),
    as `build_runner`'s does. Inside a remote box the repository is the box's own clone and the key
    is never needed; on THIS worker (#1438) a card of a foreign repository would otherwise be
    fetched under the project's own key, replacing the default repository's checkout."""
    from beeverforge.adapters.environment.registry import build_observer
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.credentials import (
        axis_answer_for,
        deployment_forge_provider,
        deployment_forge_token,
        deployment_tracker_provider,
        stored_token_provider,
    )
    from beeverforge.loader import load_manifest
    from beeverforge.observability.registry import journal_for
    from beeverforge.orchestrator.promotion import PromotionRunner
    from beeverforge.paths import events_file

    # WHAT THIS DEPLOYMENT CAN MINT FOR THIS PROJECT'S FORGE — `None` for a vendor whose
    # credential row declares no mint (#162). It was `github_app_token_from_env()`,
    # unconditional: an Azure project with no forge credential of its own handed a GitHub App
    # token to its observer and to the repo fetch, which is the cross-vendor leak one axis over.
    # It also spent an HTTPS round trip minting a token for a forge that could never use it.
    app_tok = deployment_forge_token(project)  # observer takes a static token (short op)
    # Resolved here too: the promotion path reads the manifest for the deploy/verify commands, and
    # a URL-registered project would otherwise look for it under `https:/...` (#65).
    # read once and handed on, as in `build_runner` (#236)
    forge_found = axis_answer_for(project, "forge")
    tracker_found = axis_answer_for(project, "tracker")
    forge_tok, tracker_tok = forge_found.value, tracker_found.value
    repo_path = resolve_repo_path(project, token=forge_tok or app_tok, cache_key=repo_key)
    forge_provider = (stored_token_provider(project, "forge", forge_found)
                      if forge_tok
                      else deployment_forge_provider(project))
    return PromotionRunner(
        # the REGISTRY decides which provider — the factory composes a runner, it does not pick
        # a vendor (a client on Jira changes one registry value and nothing here). The re-minting
        # provider is the AXIS VENDOR's own (the App minter on the reference vendor, None on a
        # vendor that declares none) — see `build_runner` for the measurement.
        tracker=build_tracker(project, token=tracker_tok,
                              token_provider=(stored_token_provider(project, "tracker",
                                                                    tracker_found)
                                              if tracker_tok
                                              else deployment_tracker_provider(project))),
        # …and here, for the same reason (#236): see `build_runner`
        forge=build_forge(project, token=forge_tok, token_provider=forge_provider),
        # THE OBSERVER READS THE FORGE'S TOKEN THE WAY THE FORGE DOES (#589): it was handed the
        # string read at composition, so a promotion that outlived it observed under an expired one
        observer=build_observer(project, token=forge_tok or app_tok,
                                token_provider=forge_provider),
        manifest=load_manifest(project, repo_root=repo_path),
        events=journal_for(events_file(project, issue)),
        # AND WHICH LANGUAGE IT SAYS ALL OF THAT IN (#160). Every sentence the promotion runner
        # produces is unprompted, and most land on the TICKET — the one surface a project has
        # whether or not a channel is configured, and so the one where an English-only narration
        # reached a client who had declared otherwise.
        language=str(getattr(project, "language", "") or ""),
        # THE PROJECT'S CHANNEL, not the project-less fallback. `notifier_from_env`'s own
        # docstring says it: "Slack routing needs a project's channel — use
        # notifier_for_project(project)" — and both builders called the other one with `project`
        # right there in scope. Everything these two runners escalate ("staging deploy/health
        # failed", "prod verification failed — rolling back", "awaiting a human's approval") went
        # to a NullNotifier and was dropped, silently, unless a global Telegram happened to be set.
        # The instruction was written down and not followed, in the file that wrote it.
        notifier=notifier_for_project(project),
    )
