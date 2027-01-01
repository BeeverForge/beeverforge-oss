"""ContainerSandbox — the real ephemeral environment (Docker).

Production path (ADR-0001 D-4): the container is where isolation is actually kept.

Design (clone-based, self-contained):
- On the host, make an ephemeral local clone of the repo (fast, self-contained
  `.git` — avoids the git-worktree-in-container path problem) on a fresh branch.
- Bind-mount that clone into a container built from a per-stack base image that
  already has the toolchain + git + the `claude` CLI. The container sees only
  `/workspace`, nothing else of the host.
- A dep-cache volume can be mounted so we don't pay a full install per job
  (`cache_volume`; unset by default, because sharing a cache across projects is a
  deployment's decision, not this class's).
- Auth is injected as env at run time (subscription token or API key), never baked.
- CPU and memory limits bound the blast radius: `--cpus` and `--memory`, applied on
  every run.

WHAT THIS BOX DOES **NOT** DO, stated because it used to claim the opposite. These
lines, and the matching ones in `base.py` and `registry.py`, said the box denied
egress unless allowed. It does not, and it cannot: `network` defaults to `bridge`,
which is **full outbound internet**, and it has to be — the harness dials its API and
the manifest's `setup:` runs `pip install` / `dotnet restore` / `npm ci`. Cutting the
box off from the internet would break every job.

A false security claim is worse than no claim, because it is consumed as a control:
somebody deciding what a client's box may touch reads a promise of egress control and
stops thinking. The true statement is the useful one — **anything the box's network can
reach is reachable by code the agent wrote** — and a deployment that needs that
bounded sets `network` to its own egress-restricted network or proxy, which is now a
knob the registry can actually pass (it constructed this class with `image=` alone,
so all four of the others were unreachable).

ADR-0037 makes the image the CLIENT's, which turns "what can this box reach?" from a
theoretical question into one somebody will genuinely ask.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

from beeverforge import gitcredential, gitowner, gitpin
from beeverforge.adapters.credential import foundry, package_feeds
from beeverforge.adapters.sandbox import box_ca
from beeverforge.adapters.sandbox.base import (
    DaemonTimedOut,
    OutputBuffer,
    SandboxAdapter,
    Workspace,
    run_and_stream,
)
from beeverforge.adapters.sandbox.host_fetch import (
    bring_the_workspace_to,
    rebase_in_the_hosts_own_repository,
    said_of_the_rebase,
)
from beeverforge.adapters.sandbox.host_push import (
    keep_the_remote_tip,
    push_from_the_hosts_own_repository,
)
from beeverforge.adapters.sandbox.pull import PullCredential
from beeverforge.adapters.sandbox.setup_credential import (
    Handed,
    SetupCredential,
    left_in_the_container,
)
from beeverforge.adapters.sandbox.stopping import (
    COMMAND_VAR,
    Started,
    Stop,
    adopted,
    own_group,
)
from beeverforge.observability import logs
from beeverforge.project_options import BOX_PRIVILEGES
from beeverforge.util.causes import START_CUT, its_end

log = logging.getLogger("beeverforge.sandbox.container")

_AUTH_ENV_VARS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")
_GATE_SECRET = "BEEVERFORGE_GATE_SECRET"
_WORKDIR = "/workspace"
#: The mode of a workspace made under `BEEVERFORGE_WORK_DIR`: the owner and the work dir's group or
#: ACL principals in (an ACL's mask is the group bits), "other" kept out (#519).
_SHARED_WORKSPACE_MODE = 0o770

#: Where the framework's harness toolbox is mounted inside the box (ADR-0037 D2).
#:
#: Under `/opt` and namespaced, because it is grafted into an image the framework does not control
#: and must not collide with anything a client could reasonably already have there.
TOOLBOX_MOUNT = "/opt/beeverforge-toolbox"

#: Where the OPERATOR's guidelines directory is mounted inside the box (#318, review of #328).
#:
#: Under `/opt` and namespaced for the same reason the toolbox is: it is grafted into an image the
#: framework does not control. READ-ONLY, because nothing in a job has any business writing to the
#: organisation's standards, and because the same directory is mounted into every box on the
#: deployment — one job's edit would be the next job's rules.
GUIDELINES_MOUNT = "/opt/beeverforge-guidelines"

#: Where the PRODUCT's documents are mounted inside the box: the job's
#: read-only export of the product's context repository (`runtime/product_material.py`).
#:
#: Under `/opt` and namespaced, like the two above, and OUTSIDE `/workspace`, the bind-mounted clone
#: the job commits with `git add -A`: nothing of the product's documents can reach the pull
#: request. READ-ONLY, because the builder reads the requirement and the material it cites and has
#: no business writing to them: a write there fails with the mount's own refusal.
PRODUCT_MOUNT = "/opt/beeverforge-product"

#: Where `stage_input` puts a file the command line must not carry (#326). UNDER `/tmp`, NOT under
#: the workspace: the workspace is the bind-mounted clone and the job commits with `git add -A`, so
#: a prompt staged in the tree would be committed into the ticket's own pull request.
_INPUT_DIR = "/tmp/beeverforge-input"


def _redact(text: str) -> str:
    return re.sub(r"(https://)[^@/\s]+@", r"\1***@", text)


def _container_name(project: str | None, safe_branch: str) -> str:
    """A box name that is unique per project and readable in `docker ps`.

    Was `f"sdlc-{safe_branch}"` with the branch `sdlc/<issue>` — so project A's #12 and
    project B's #12 were both `sdlc-sdlc-12`. One deployment hosts N projects, which makes that
    a certainty the day a second client is onboarded rather than an edge case.

    Docker accepts `[a-zA-Z0-9][a-zA-Z0-9_.-]*`; registry project names are free text, so anything
    else collapses to `-`. Readable matters as much as unique: `docker ps` during an incident has
    to say whose box this is, which is also why the branch's own prefix is dropped rather than
    repeated — `beeverforge-acme-12`, not `beeverforge-acme-beeverforge-12`. The one thing this
    name must stay is STABLE across every entry of the same job (a fresh run, a repair, a resume):
    the panel and `docker ps` find a job's box by it."""
    tail = safe_branch.removeprefix("beeverforge-") or safe_branch
    parts = [p for p in ("beeverforge", re.sub(r"[^a-zA-Z0-9_.-]+", "-", project or "").strip("-"),
                         tail) if p]
    return "-".join(parts)


#: How long a host command may take before `_host` gives up on it (`subprocess.TimeoutExpired`).
_HOST_TIMEOUT = 120
#: The most characters of docker's or git's own words an error of this box quotes, the END kept: the
#: reason comes last, after every layer that was pulled. They were cut at 300, inside a word, before
#: anything kept them, so the "whole" reason of a job that failed ended there too. Under
#: `contracts/run.py::FAILURE_MAX`, which leaves room for the sentence around them.
SAID_MAX = 4000

#: How long the pull of an absent image may take, with a credential or without one.
_PULL_TIMEOUT = 900


def _in_its_words(said: str) -> str:
    """What docker or git said, as an error of the box quotes it: `SAID_MAX` characters, the end
    kept, and the start that was dropped marked where it was."""
    return its_end(said, SAID_MAX, mark=f"{START_CUT} ")


def _host(cmd: list[str], timeout: int = _HOST_TIMEOUT,
          env: dict[str, str] | None = None) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _from_the_forge(cmd: list[str], remote_url: str | None) -> tuple[int, str]:
    """Run a host git `cmd` that reaches `remote_url`, or a person's `origin` where there is none,
    handed its sign-in by its environment when the address carries one (#744); otherwise it runs
    as every other host command does. `env` is passed only when there is one: a call with none
    keeps `_host`'s two-argument shape, which the suite's `_host` doubles (`def host(cmd,
    timeout=120)`) are written against."""
    cmd, env = gitcredential.signed(cmd, theirs=remote_url is None)
    return _host(cmd) if env is None else _host(cmd, env=env)


def _origin_of(repo: Path | None) -> str:
    """The URL of the repository's `origin`, read as its owner (#733): the push and the rebase
    reach it when the forge gave no URL of its own. Raises `gitowner.Refused` as it is, and a
    `RuntimeError` with git's words and the remedy when git could not say."""
    done = gitowner.run_git(repo, ["remote", "get-url", "origin"], timeout=_HOST_TIMEOUT)
    if done.returncode == 0:
        return done.stdout.strip()
    said = " ".join(f"{done.stdout}{done.stderr}".split()) or f"git exited {done.returncode}"
    raise RuntimeError(
        f"could not resolve origin remote: {_redact(said)} — give {repo} an `origin` remote (`git "
        f"-C {shlex.quote(str(repo))} remote add origin <url>`, as its owner), or register the "
        "project's forge URL")


def _must(args: list[str], what: str, served: Sequence[str] = (),
          remote_url: str | None = None) -> None:
    """Run a git step of the workspace, or raise saying which failed. `served` is the option that
    made a local repository's owner serve it (`gitowner`), empty when nobody did; `remote_url` is
    the forge URL the step reaches, None when it reaches none."""
    rc, out = _from_the_forge(args, remote_url)
    if rc != 0:
        raise _unread(out, served, f"{what} failed ({rc})")


def _unread(out: str, served: Sequence[str], what: str) -> RuntimeError:
    """The failure of a read. Served by the owner, git's own words lead, uncut, and what was being
    done follows, or leads where git left no words; otherwise `what` and the first of git's
    words."""
    words = _redact(out).strip()
    if served and not words:
        return gitowner.Refused(what, "git said nothing more")
    if served:
        return gitowner.Refused(words, detail=what)
    return RuntimeError(f"{what}: {_in_its_words(words)}")


def _served_by_its_owner(remote_url: str | None,
                         repo_path: Path) -> AbstractContextManager[list[str]]:
    """`gitowner.upload_pack` for a fetch from the forge, or from the clone's `origin`: that is a
    name, and the directory it names is `repo_path`."""
    return gitowner.upload_pack(remote_url or repo_path)


def _quietly(served: Sequence[str]) -> list[str]:
    """The clone's `served` option, and no progress line before what git says of a failure."""
    return ["--quiet", *served] if served else []


#: The wait before the one retry of a `docker rm -f` the daemon did not finish within
#: `_HOST_TIMEOUT` (#608). Measured on a deployment: the daemon was slow to remove a box whose
#: processes the OOM killer had just killed, and finished on its own minutes later. One short
#: retry covers a daemon that was busy for a moment; a longer one would only hold the job while a
#: person could already be told the one command that frees it.
REMOVE_RETRY_WAIT = 10.0


#: How long `remove_the_box` waits for a removal the daemon says is "already in progress" (ten
#: minutes), and how often it asks for the removal again until the container is gone. Seen on a
#: busy host: the daemon needed over two minutes to remove the box of a card just built.
REMOVE_PROGRESS_LIMIT = 600.0
REMOVE_PROGRESS_LOOK = 10.0


def _removal_state(out: str) -> str:
    """What the answer of a failed `docker rm -f` says: "going" when the daemon is still removing
    the box, "gone" when there is no such container, "" for any other error."""
    low = (out or "").lower()
    if "removal of container" in low and "already in progress" in low:
        return "going"
    if "no such container" in low:
        return "gone"
    return ""


def _id_of(cname: str) -> str | None:
    """The id of the container that holds the name `cname`; None when the daemon says there is no
    such container, "" when it could not say."""
    try:
        rc, out = _host(["docker", "container", "inspect", "-f", "{{.Id}}", cname])
    except subprocess.TimeoutExpired:
        return ""
    if rc == 0:
        found = re.search(r"\b[0-9a-f]{64}\b", out)
        return found.group() if found else ""
    return None if _removal_state(out) == "gone" else ""


def remove_the_box(cname: str, *, sleep: Callable[[float], None], at_start: bool,
                   clock: Callable[[], float] = time.monotonic) -> tuple[int, str]:
    """`docker rm -f <cname>`, tried again once after `REMOVE_RETRY_WAIT` when the daemon does not
    finish it within the bound, and refused with one sentence (`DaemonTimedOut`) when it does not
    finish the second time either.

    A daemon that answers "removal ... is already in progress" is still removing the box: that is
    not a failure, so the removal is asked for again every `REMOVE_PROGRESS_LOOK` s, which also
    finishes one the daemon gave up on, until the box is gone, up to `REMOVE_PROGRESS_LIMIT` s, then
    refused. "No such container" is a removal that succeeded. Those repeats name the box BY ITS ID,
    read when the daemon first says so: the name is free once the box is gone, and a repeat by name
    could remove the box the card was started again in. An id that could not be read then is not
    read later for the same reason: the name is only looked at until no box holds it.

    `sleep` and `clock` are the clocks the waits are read from, so a test waits on none. `at_start`
    says which removal this is: the leftover of an interrupted attempt, which keeps this job from
    starting, or the job's own box after its run, which keeps nothing from finishing but is left on
    the host. Either way the remedy is the same command, by name."""
    argv = ["docker", "rm", "-f", cname]
    then = ("so this job could not start; run `docker rm -f {name}`, then resume" if at_start
            else "after its run, so it is still on the host; run `docker rm -f {name}` to "
                 "remove it")
    try:
        rc, out = _host(argv)
    except subprocess.TimeoutExpired:
        log.warning("the Docker daemon did not remove the box %s within %d s; trying once more in "
                    "%g s", cname, _HOST_TIMEOUT, REMOVE_RETRY_WAIT)
        sleep(REMOVE_RETRY_WAIT)
        try:
            rc, out = _host(argv)
        except subprocess.TimeoutExpired:
            raise DaemonTimedOut(
                f"the Docker daemon did not remove the {'leftover ' * at_start}box {cname!r} "
                f"within {_HOST_TIMEOUT} s, twice, {then.format(name=cname)}.",
                name=cname) from None
    if rc == 0:
        return rc, out
    state = _removal_state(out)
    if state == "gone":
        return 0, out
    if state != "going":
        return rc, out
    deadline = clock() + REMOVE_PROGRESS_LIMIT
    box, last = _id_of(cname), ""
    while box is not None:
        sleep(REMOVE_PROGRESS_LOOK)
        if box:
            try:
                rc, out = _host(["docker", "rm", "-f", box])
            except subprocess.TimeoutExpired:
                rc, out = 1, ""  # a daemon too busy to answer has not said that the box is gone
            state = _removal_state(out)
            if rc == 0 or state == "gone":
                return 0, out
            words = " ".join(_in_its_words(out).split()).rstrip(".")
            if words and not state and words not in last:  # another refusal, said once
                last = f"; the daemon last said: {words}"
                log.warning("the Docker daemon did not remove the box %s%s", cname, last)
        elif _id_of(cname) is None:
            break
        if clock() >= deadline:
            raise DaemonTimedOut(
                f"the Docker daemon did not finish removing the {'leftover ' * at_start}box "
                f"{cname!r} within {REMOVE_PROGRESS_LIMIT:g} s, {then.format(name=cname)}{last}.",
                name=cname)
    return 0, out


#: The link-local address a cloud machine's instance metadata — and the tokens of the identity its
#: platform gave it — is served from, on every major cloud.
METADATA_ADDRESS = "169.254.169.254"

#: WHAT A METADATA SERVICE SAYS TO A REQUEST THAT CARRIES NO METADATA HEADER — per path, the words
#: only the service itself answers with. Each request asks for nothing and presents no header, so
#: no endpoint hands it a token: Azure refuses naming the header it wants, GCP names
#: `Metadata-Flavor`, AWS lists its index (`ami-id`), or, where only session tokens are accepted,
#: answers 401. A proxy in the path that cannot reach the address answers with its own refusal,
#: which says none of these (#376); a proxy that CAN reach it forwards the service's own answer,
#: which still does.
_METADATA_ANSWERS = (
    ("/metadata/instance?api-version=2021-02-01", ("Required metadata header not specified",)),
    ("/computeMetadata/v1/", ("Metadata-Flavor",)),
    ("/latest/meta-data/", ("ami-id", " 401 Unauthorized")),
)

#: THE CONTROL: a path no metadata service serves (review of #377). Asked beside the three, so an
#: answer that is the same everywhere — something answering for every path, which is a proxy — can
#: be told from a service answering its own paths in words this build does not know.
_CONTROL_PATH = "/beeverforge-not-a-metadata-path"

_PROBE_MARK = "@@probe "
_PROBE_END = "@@end"


def _answered_as_metadata(out: str, *, address: str = METADATA_ADDRESS) -> tuple[bool | None, str]:
    """What the probe's output says about `address`: `(True, "")` a metadata service answered in
    its own words; `(False, "")` nothing did; `(None, why)` it cannot be said.

    NEVER "SAFE" BY NOT RECOGNISING (review of #377). An answer this build does not know is a
    service it does not know, or Azure's refusal reworded, and both are a box that reaches a live
    endpoint; so it is `None`, "could not be measured", which the doctor reports red. `False` is
    only: no HTTP answer on any metadata path, or one answer for every path, the control included,
    that names `address` — a proxy saying it could not connect there (Docker Desktop:
    `403 connecting to 169.254.169.254:80: … unreachable network`, #376)."""
    if _PROBE_END not in out:
        return None, "the probe did not run to its end"
    answers: dict[str, str] = {}
    for section in out.split(_PROBE_MARK)[1:]:
        path, _, answer = section.partition("\n")
        answers[path.strip()] = answer.split(_PROBE_END, 1)[0].strip()
    for path, words in _METADATA_ANSWERS:
        if any(word in answers.get(path, "") for word in words):
            return True, ""
    spoken = [answers.get(path, "") for path, _ in _METADATA_ANSWERS]
    spoken = [a for a in spoken if a.startswith("HTTP/")]
    if not spoken:
        return False, ""
    control = answers.get(_CONTROL_PATH, "")
    if (address in control and control.startswith("HTTP/")
            and all(a == control for a in spoken)):
        return False, ""
    return None, (f"something on {address} answered, in words no metadata service this build knows "
                  f"uses (`{spoken[0].splitlines()[0][:120]}`)")


def a_namespace_that_is_not_the_boxs_own(mode: str) -> str:
    """Why a route cannot be written for a box on the network `mode` without being written for
    something else, or `""` when it can (#1236).

    THE ROUTE BELONGS TO A NETWORK NAMESPACE, and a box on `host` has the HOST's: a sidecar that
    holds `NET_ADMIN` there adds the blackhole to the machine's own routing table, where it stays
    after the sidecar exits, and the worker then cannot ask the metadata endpoint for its own
    identity (the Foundry tokens, an Azure DevOps `identity: workload`). `container:<id>` shares
    another container's. Neither is the box's own, so the cut is refused by name."""
    mode = (mode or "").strip()
    if mode == "host" or mode.startswith("container:"):
        owner = "the host's own" if mode == "host" else "another container's"
        return (f"its network is `{mode}`, which is {owner} network namespace, and the cut is a "
                f"route written into the namespace it is made in, which would then be {owner} "
                f"too — give the project's box a network of its own (`bridge`, or a network "
                f"created for it)")
    return ""


def cut_off_from_the_metadata_endpoint(cname: str, *, address: str = METADATA_ADDRESS) -> str:
    """Make `address` unreachable from the box `cname` — from OUTSIDE it — and answer `""` when it
    is, or the one sentence that says why it could not be (#1236).

    A project that chose the machine's identity for Foundry is handed a token for Foundry's
    audience and nothing of the machine's identity, and a box on a cloud VM reaches the endpoint
    that mints the rest. MEASURING THAT (`metadata_reached`) leaves the host's firewall to somebody
    who read the doctor; this makes it true of the box, with no rule on the host.

    A SIDECAR THAT SHARES THE BOX'S NETWORK NAMESPACE (`--network container:`), holds `NET_ADMIN`
    and nothing else, adds a blackhole route for the one address and exits. The route belongs to the
    namespace, and the box — which was never given `NET_ADMIN` — cannot remove it: measured, `ip
    route del` in the box answers "Operation not permitted", `nc` to the address fails at once, and
    an address beside it still answers. The image is the one the doctor already runs
    (`UTILITY_IMAGE`), not the client's, which may carry no `ip`. Said as a refusal when it cannot
    be done: the box is then not started, because a box that cannot be cut off from the identity
    would be handed a Foundry token beside it."""
    from beeverforge.adapters.preview.compose import UTILITY_IMAGE

    # THE NAMESPACE THE ROUTE WILL BE WRITTEN IN IS ASKED OF THE BOX, not of the setting that
    # asked for it: what a daemon did with `--network` is what decides whose route this is
    rc, mode = _host(["docker", "inspect", "--format", "{{.HostConfig.NetworkMode}}", cname])
    if rc != 0 or (shared := a_namespace_that_is_not_the_boxs_own(mode)):
        said = " ".join((mode or "").split())[:120]
        why = f"docker could not say what network it is on ({said})" if rc != 0 else shared
        return (f"the box {cname!r} could not be cut off from this machine's metadata endpoint "
                f"({address}), so it was not started: {why}")
    rc, out = _host(["docker", "run", "--rm", "--network", f"container:{cname}",
                     "--cap-drop", "ALL", "--cap-add", "NET_ADMIN",
                     "--security-opt", "no-new-privileges",
                     UTILITY_IMAGE, "ip", "route", "add", "blackhole", f"{address}/32"])
    if rc == 0:
        return ""
    why = " ".join((out or "").split())[:200] or f"docker exited {rc}"
    return (f"the box {cname!r} could not be cut off from this machine's metadata endpoint "
            f"({address}), so it was not started — a project that names the Foundry token is "
            f"handed a token for Foundry and nothing of this machine's identity (`box.feeds` is "
            f"handed one for its package feeds, under the same rule), and the cut is "
            f"made by a short-lived {UTILITY_IMAGE} container that shares the box's network and "
            f"holds NET_ADMIN, so that image has to be pullable and allowed to add a route "
            f"({why})")


def metadata_reached(network: str, *, address: str = METADATA_ADDRESS,
                     cut_off: bool = False) -> tuple[bool | None, str]:
    """Whether a container on `network` — the box's — reaches this machine's metadata endpoint,
    MEASURED now: `(True|False, subnet)`, or `(None, why)` when it could not be measured (#373).

    WHY IT IS ASKED. A deployment that declares the machine's own identity makes that endpoint a
    credential: whoever reaches it can mint the identity's token, and a box runs agent-written
    code. Where it reaches, nothing in the box is bounded by the job — so the doctor measures it
    rather than trusting a note in a setup guide.

    REACHED MEANS THE SERVICE ANSWERED AS ITSELF (`_METADATA_ANSWERS`), not that something spoke
    HTTP. This counted any status line, and behind Docker Desktop's proxy that was the proxy saying
    `403 … unreachable network` — a red line and an `iptables` rule on a laptop with no endpoint
    at all (#376). Plain HTTP over `nc`, because `wget` prints no body on an error status and the
    service's refusal IS an error status. A throwaway container with no capability and no way to
    gain one, on the box's network and nothing else.

    `subnet` is the network's, for the remedy: blocking the address for that subnet, on the host,
    closes it for boxes and leaves the worker — on its own network — its identity. `address` is
    for the suite, which stands up a service of its own to prove the positive.

    `cut_off` MEASURES A CONTAINER STARTED THE WAY A FOUNDRY PROJECT'S BOX IS (#1236): the probe
    container is started, cut off from the address (`cut_off_from_the_metadata_endpoint`), and
    asked then, so the answer is about the box and not about the network it sits on."""
    # THE PREVIEW'S REACH PROBE'S IMAGE, for the same reason — `sh` and busybox, nothing else.
    from beeverforge.adapters.preview.compose import UTILITY_IMAGE

    requests = " ".join(f"'{path}'" for path in [p for p, _ in _METADATA_ANSWERS] + [_CONTROL_PATH])
    script = (f'for p in {requests}; do echo "{_PROBE_MARK}$p"; '
              f'printf "GET %s HTTP/1.0\\r\\nHost: {address}\\r\\n\\r\\n" "$p" '
              f'| nc -w 3 {address} 80 2>&1 | head -c 4096; echo; done; echo {_PROBE_END}')
    try:
        if cut_off:
            rc, out = _probe_a_box_cut_off(network, address, script)
        else:
            rc, out = _host(["docker", "run", "--rm", "--network", network, "--cap-drop", "ALL",
                             "--security-opt", "no-new-privileges", UTILITY_IMAGE, "sh", "-c",
                             script])
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"docker could not be asked ({type(exc).__name__})"
    if rc != 0:
        return None, f"the probe on `{network}` could not run: {out.strip()[:160]}"
    answered, why = _answered_as_metadata(out, address=address)
    if answered is None:
        return None, why
    try:
        _, subnet = _host(["docker", "network", "inspect", network, "--format",
                           "{{range .IPAM.Config}}{{.Subnet}} {{end}}"], timeout=30)
    except (OSError, subprocess.SubprocessError):
        subnet = ""
    return answered, (subnet.split() or [""])[0]


def _probe_a_box_cut_off(network: str, address: str, script: str) -> tuple[int, str]:
    """`script`, run in a container on `network` that has been cut off from `address` the way a
    Foundry project's box is, as `docker run` would have run it: `(exit code, output)`. Started
    detached with `--rm`, and stopped with `kill`, which removes it."""
    from beeverforge.adapters.preview.compose import UTILITY_IMAGE

    if shared := a_namespace_that_is_not_the_boxs_own(network):
        return 1, (f"a box on `{network}` cannot be cut off from the endpoint, so it cannot be "
                   f"measured as one: {shared}")
    probe = f"beeverforge-metadata-probe-{uuid.uuid4().hex[:8]}"
    rc, out = _host(["docker", "run", "-d", "--rm", "--name", probe, "--network", network,
                     "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                     UTILITY_IMAGE, "sleep", "60"])
    if rc != 0:
        return rc, out
    try:
        if said := cut_off_from_the_metadata_endpoint(probe, address=address):
            return 1, said
        return _host(["docker", "exec", probe, "sh", "-c", script])
    finally:
        _host(["docker", "kill", probe])


def _materialize_workspace(*, repo_path: Path, host_clone: Path, base_branch: str,
                           branch: str, checkout_existing: bool,
                           remote_url: str | None = None) -> str | None:
    """Clone `repo_path` into `host_clone` and put it on `branch` — the box's working tree, and
    answer the commit the workspace's diff is measured from (`Workspace.base_commit`), or None
    when there is nothing better to measure from than the base's name.

    EVERY GIT STEP IS CHECKED. None of these exit codes was looked at once, and the failure that
    produces is the quietest one available: a clone that fails leaves `host_clone` EMPTY, it is
    bind-mounted as /workspace anyway, `setup:` succeeds against nothing, `pytest` collects
    nothing and exits 5 — and an agent would be asked to implement a ticket in an empty
    directory. Found by running `beeverforge box prove` inside the compose worker.

    Module-level, docker-free, so the branch topology is testable against real git repos."""
    # A clone has its own refs, so a branch a person has out in a working tree of `repo_path` does
    # not stop it: unlike the worktree box, this one never raises `BranchHeldElsewhere` (#623).
    with gitowner.upload_pack(repo_path) as served:
        _must(gitpin.argv(["clone", "--no-local", *_quietly(served), "--", str(repo_path),
                           str(host_clone)]),
              f"cloning {repo_path} into the box's workspace", served)
    if checkout_existing:
        # FETCH THE PR BRANCH FROM THE FORGE, NOT FROM THE CACHE. This clone's `origin` is the
        # worker's cache DIRECTORY (cloned by path above), which only ever holds the base branch its
        # syncs check out — the PR branch lives one hop upstream. And the cache's own origin
        # deliberately carries no credential (agents read that checkout), so reaching through it
        # cannot work on a private repository either.
        #
        # `remote_url` is the forge's authenticated URL, passed as an ARGUMENT so git does not
        # persist it — the same discipline `publish_branch` uses for the push, and the same one
        # RepoCache uses for its fetches. It matters here specifically: this clone is
        # bind-mounted into the box, where untrusted code runs.
        #
        # FOUND LIVE (fx-mono#1's adjust, 2026-08-04): "couldn't find remote ref sdlc/1" on a
        # branch sitting right there on the forge — every container-sandbox CI repair and human
        # adjust on a private repository failed this way, blaming the branch for a missing
        # password.
        source = remote_url or "origin"
        # A failed fetch here would leave the clone on the BASE branch, so a CI repair would run
        # against code that does not contain the change it is repairing — hence `_must`.
        with _served_by_its_owner(remote_url, repo_path) as served:
            _must(gitpin.argv(["-C", str(host_clone), "fetch", *served, "--", source,
                               f"+{branch}:refs/remotes/origin/{branch}"]),
                  f"fetching the existing branch {branch!r}", served, remote_url=remote_url)
        _must(["git", "-C", str(host_clone), "checkout", "-B", branch, f"origin/{branch}"],
              f"checking out {branch!r}")
        # A REOPENED PULL REQUEST IS MEASURED FROM WHERE IT LEFT THE BASE, as the worktree box
        # measures it (#168): the base as the forge holds it now, and its merge-base with the work.
        # A card's own base is not in this clone at all, so the name alone would hand every reader
        # of the diff a range git cannot resolve (#354).
        from beeverforge.adapters.sandbox.worktree import _is_this_repo

        if not remote_url or _is_this_repo(remote_url, repo_path):
            return None
        _read_the_forges_base(host_clone, base_branch, remote_url)
        rc, out = _host(["git", "-C", str(host_clone), "merge-base", "FETCH_HEAD", "HEAD"])
        # No common history is a branch that never came from this base — nothing to measure from,
        # and `base_branch` is then read as it always was.
        return out.strip() if rc == 0 else None
    _must(["git", "-C", str(host_clone), "checkout", "-b", branch,
           _the_base(host_clone, base_branch, remote_url, repo_path)],
          f"creating {branch!r} from {base_branch!r}")
    # THE COMMIT, NOT THE NAME (#354). A base read from the forge is `FETCH_HEAD`, which no ref
    # keeps, so a diff spelled `<base_branch>..HEAD` inside the box died on "unknown revision" and
    # a stacked job was judged on no diff at all: `diff_unreadable`, its risk and protected-path
    # checks taken on an empty list (review of #355). Recorded for every fresh job, so what a job
    # is measured from never depends on which refs its clone happens to carry.
    rc, out = _host(["git", "-C", str(host_clone), "rev-parse", "HEAD"])
    return out.strip() if rc == 0 else None


def _lease_of(host_clone: Path, branch: str, checkout_existing: bool) -> str:
    """What this box's first push may replace (`Workspace.lease`, #11): the branch's tip as
    `_materialize_workspace` fetched it on a resume or a repair, and nothing — the branch must not
    be on the remote — on a fresh start. The clone is never the remote, so there is always one."""
    if not checkout_existing:
        return ""
    from beeverforge.adapters.sandbox.worktree import _tip

    return _tip(host_clone, f"refs/remotes/origin/{branch}")


def _the_base(host_clone: Path, base_branch: str, remote_url: str | None, repo_path: Path) -> str:
    """What a fresh job's branch is cut from: the base it was handed, wherever it is (#354).

    The clone is made from the worker's cache, which is synced to the manifest's base alone, so a
    card's `base_branch` — stacked work, starting from a predecessor still in review — is not in
    it, and `checkout -b` died on "is not a commit". With a forge, the base is read from the forge;
    with none, from the clone (a branch of it, or one the cache held as `origin/<base>`). A base
    neither has is refused BY NAME, and never replaced by another: running against a base the card
    did not name is the defect.

    THE FORGE FIRST WHEN THERE IS ONE, as the worktree box does (#168). A ref that resolves in this
    clone came from the cache, and the cache refreshes the MANIFEST's base alone: its copy of any
    other branch is as old as the cache's last touch of it — the old base after the manifest's
    changed, the forge's default branch when the manifest names another. Trusting it started the
    job from code no longer on the base, silently (review of #355). The clone's own refs are read
    only where there is no forge to be behind."""
    from beeverforge.adapters.sandbox.worktree import _is_this_repo, no_such_base

    if not remote_url or _is_this_repo(remote_url, repo_path):
        # THROUGH `_host`, like every other git step of this box, so there is one door to the host
        for rev in (base_branch, f"origin/{base_branch}"):
            rc, _ = _host(["git", "-C", str(host_clone), "rev-parse", "--verify", "--quiet",
                           f"{rev}^{{commit}}"])
            if rc == 0:
                return rev
        raise RuntimeError(no_such_base(base_branch, str(repo_path)))
    _read_the_forges_base(host_clone, base_branch, remote_url)
    return "FETCH_HEAD"


def _read_the_forges_base(host_clone: Path, base_branch: str, remote_url: str) -> None:
    """Fetch `base_branch` from the forge into the clone's `FETCH_HEAD`, or refuse the job saying
    why: a branch the forge does not have BY NAME, anything else in git's own words. Nothing after
    `prepare` can succeed without the forge — the job ends by pushing to it — so refusing here
    costs nothing the job could have kept, and it refuses before an agent has spent anything."""
    from beeverforge.adapters.sandbox.worktree import _remote_has_no_such_branch, no_such_base

    with gitowner.upload_pack(remote_url) as served:
        rc, out = _from_the_forge(gitpin.argv(["-C", str(host_clone), "fetch", *served, "--",
                                               remote_url, f"refs/heads/{base_branch}"]),
                                  remote_url)
    if rc != 0:
        if _remote_has_no_such_branch(out):
            raise RuntimeError(no_such_base(base_branch, "the forge"))
        raise _unread(out, served, f"could not read {base_branch!r} from the forge, the base this "
                                   "job starts from and is measured against")


#: ENDS ONE COMMAND'S PROCESSES INSIDE THE BOX (#455), run there by the box's own user with the
#: command's mark as `$1` (`stopping.Started`): killing the `docker exec` client on the host leaves
#: them to the daemon. Sweeps `/proc` again until a sweep finds none, so it also waits for what it
#: killed to be gone and finds a child forked meanwhile; a zombie's environment reads empty and is
#: passed over. `tr`, because a busybox `grep` stops reading at a NUL. Exit 0 says nothing is left,
#: and exit 3, in both sweeps, that nothing could be looked for and why.
_END_THE_COMMAND = r"""
command -v tr >/dev/null && command -v grep >/dev/null || {
  echo "its image has no tr or no grep: add them to the image"; exit 3; }
[ -r /proc/self/environ ] || { echo "its user cannot read /proc there"; exit 3; }
n=0
while [ "$n" -lt 50 ]; do
  n=$((n + 1)); found=
  for d in /proc/[0-9]*; do
    if tr '\000' '\n' 2>/dev/null <"$d/environ" | grep -qxF "$1"; then
      found="$found ${d#/proc/}"; kill -9 "${d#/proc/}" 2>/dev/null
    fi
  done
  [ -z "$found" ] && exit 0
  sleep 0.1 2>/dev/null || sleep 1
done
echo "still there after $n kills:$found"; exit 1
"""

#: ENDS EVERYTHING IN THE BOX BUT THE BOX (#506), for a stop: the container is the job's alone, so
#: every process in it was started by the job, one that dropped the mark (`env -i`) included. All
#: shell builtins, so it starts none of its own between two looks; a zombie runs nothing and is
#: passed over. SPARES THE BOX: process 1 (the init) and the `sleep infinity` it runs (`_start`),
#: whose end is the container's; `read` drops the NUL between its words. THE FIRST ONE ONLY, by
#: its number: it was started before the job had anything to run, and a namespace whose numbers
#: start over does so above 300. REFUSES WHERE PROCESS 1 IS NOT THAT INIT: in any other process
#: namespace the rest would not be the job's. Exit 0 says nothing is left.
_END_THE_JOB = r"""
{ read -r first </proc/1/cmdline; } 2>/dev/null
case $first in *sleep*infinity*) ;; *) echo "its process 1 is not the box's own"; exit 3 ;; esac
box=
for d in /proc/[0-9]*; do
  pid=${d#/proc/}; line=
  { read -r line <"$d/cmdline"; } 2>/dev/null
  [ "$line" = sleepinfinity ] && [ "$pid" -lt "${box:-99999999}" ] && box=$pid
done
n=0
while [ "$n" -lt 50 ]; do
  n=$((n + 1)); found=
  for d in /proc/[0-9]*; do
    pid=${d#/proc/}; line=
    if [ "$pid" = 1 ] || [ "$pid" = "$$" ] || [ "$pid" = "$box" ]; then continue; fi
    { read -r line <"$d/stat"; } 2>/dev/null || continue
    line=${line##*) }
    case ${line%% *} in Z | X) continue ;; esac
    found="$found $pid"; kill -9 "$pid" 2>/dev/null
  done
  [ -z "$found" ] && exit 0
  sleep 0.1 2>/dev/null || sleep 1
done
echo "still there after $n kills:$found"; exit 1
"""

#: Said after a refused `docker run` whose daemon had no init to give the box (#532): Docker ships
#: one, and podman's docker-compatible socket needs `catatonit` and refuses the run without it.
_NO_INIT_BINARY = (" — the box is started with `--init` (#532), and this daemon has no init binary "
                   "to give it: on podman, install `catatonit`")


#: The capabilities a box keeps unless its project asks for Docker's defaults: installing packages
#: (apt drops to a user of its own, dpkg changes owners), starting a database as its own user and
#: signalling it, and serving on a low port.
_BOX_CAPABILITIES = ("CHOWN", "DAC_OVERRIDE", "FOWNER", "KILL", "SETGID", "SETUID",
                     "NET_BIND_SERVICE")


class ContainerSandbox(SandboxAdapter):
    #: THE IMAGE'S PYTHON IS THIS JOB'S ALONE: one container a job, so what appears in it is the
    #: job's, and may be taken out again (`orchestrator/hand_installed.py`). A box that does not say
    #: so is left alone. Read through `getattr`.
    python_is_this_jobs_own = True

    #: WHETHER A STOP ENDS EVERY PROCESS THE JOB STARTED (#259, review of #504). The kill on the
    #: host reaches the `docker exec` client and the daemon keeps the process, so this box ends the
    #: container's own before a timed-out attempt keeps its work (#506, `_the_job_is_over`), and
    #: `Stop.kill_clean` says whether it could. A stop that keeps nothing needs no more than
    #: `cleanup()`'s `docker rm -f`. Read through `getattr`, as `kept_after_cleanup` is: a box that
    #: does not say is not trusted (`JobRunner._clear_the_lock_a_killed_git_left`).
    stop_ends_its_processes = True

    def __init__(
        self,
        *,
        image: str,
        #: WHOSE box this is. One deployment hosts N projects and issue numbers are
        #: per-repository, so the container name needs the project or two clients' ticket #12 are
        #: the same container. Optional because the CLI and the tests construct boxes without a
        #: project and a required argument would be a migration for no safety gain — the exit-code
        #: check in `prepare` is what makes a collision loud either way.
        project: str | None = None,
        #: The docker VOLUME (or host path) holding the framework's harness toolbox, mounted
        #: read-only at `TOOLBOX_MOUNT`. A NAME rather than a path by default, and that is not a
        #: preference: the compose worker is itself a container issuing `docker run` against the
        #: HOST's daemon, so a `-v /var/lib/beeverforge-toolbox` it passes is resolved on the host,
        #: where
        #: that path does not exist — Docker creates an empty directory and the box gets an empty
        #: toolbox, in silence. A named volume is the daemon's own object and behaves identically
        #: from a containerised or a bare-metal worker.
        toolbox: str | None = None,
        cache_volume: str | None = None,
        cpus: str = "2",
        memory: str = "4g",
        #: Registry `box.privileges`: `reduced` (also when unset) or `docker`, Docker's defaults.
        privileges: str | None = None,
        network: str = "bridge",
        #: NAMES of extra environment variables to pass through (registry `box.env`) — the
        #: harness-provider and scanner credentials a deployment's own auth shape needs. Values
        #: travel by docker's `-e VAR` pass-through form, exactly like `_AUTH_ENV_VARS`: never on
        #: a command line, never in a log. VALIDATED because each name becomes a `docker` argument
        #: — a "name" with a space or an `=` would smuggle a value (or an option) into the
        #: command, and this list is configuration, not code review.
        extra_env: tuple[str, ...] = (),
        #: The OPERATOR's guidelines directory on the HOST, mounted read-only at
        #: `GUIDELINES_MOUNT` so the agent can open a `reference/` document the index names
        #: (#318, review of #328). A deployment fact like `toolbox` above — read from the
        #: environment by the composition root, never from a project, for the supply-chain reason
        #: the setting itself is operator-only. A host PATH rather than a volume name, because it
        #: is the operator's own checkout of their standards; on a containerised worker it has to
        #: be a path the HOST's daemon can resolve, exactly as the workspace bind does.
        guidelines: str | None = None,
        #: The image's PULL CREDENTIAL (registry `box.pull_credential` / `box.pull_username`,
        #: #742): a reference resolved through the credential store for the one pull that needs
        #: it, and never passed into the box. None → the daemon pulls as it always did.
        pull_credential: PullCredential | None = None,
        #: The identity that reads the project's private package feeds (registry `box.feeds`),
        #: handed as a token to the commands the framework runs and to no other
        #: (`package_feeds.handed_to`). None → no command is handed one.
        feeds: package_feeds.PackageFeeds | None = None,
        #: What `setup:` alone is handed (registry `box.setup_identity_env`, #570): the variable
        #: and who mints the token. `setup_credential.lent` is the one door that asks for it.
        setup_credential: SetupCredential | None = None,
        #: The deployment's extra root certificates, as a path on the worker (`box_ca`): mounted
        #: read-only and named to every command. Read from the environment by the composition
        #: root, like `toolbox`, never from a project.
        ca_file: str | None = None,
    ) -> None:
        bad = [v for v in extra_env if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", v or "")]
        if bad:
            raise ValueError(
                f"box.env entries must be environment variable NAMES, got {bad!r} — a value or "
                "an option here would ride straight into the docker command line")
        # A BOX THAT IS HANDED THE FOUNDRY TOKEN IS CUT OFF FROM THE METADATA ENDPOINT, BY A ROUTE
        # IN ITS OWN NETWORK NAMESPACE (#1236): refused here, by name, where the network is not its
        # own, instead of writing the route into the host's or another container's
        if foundry.chosen(extra_env) and (shared := a_namespace_that_is_not_the_boxs_own(network)):
            raise ValueError(f"box.env names {foundry.AUTH_TOKEN_ENV}, so the box is cut off from "
                             f"the machine's metadata endpoint, and {shared}")
        if feeds is not None and (shared := a_namespace_that_is_not_the_boxs_own(network)):
            raise ValueError(f"box.feeds names the machine's identity, so the box is cut off from "
                             f"the machine's metadata endpoint, and {shared}")
        # THE GATE KEY NEVER ENTERS A BOX (`gate_seal`): job code holding it could seal its own
        # production approval. Refused by name rather than dropped, so the list says what it does.
        if _GATE_SECRET in extra_env:
            raise ValueError(
                f"box.env may not carry {_GATE_SECRET} — it is the key a production approval is "
                "sealed with, and a job holding it could approve its own release")
        self.image = image
        self.project = project
        self.toolbox = toolbox
        self.cache_volume = cache_volume
        self.cpus = cpus
        self.memory = memory
        self.network = network
        self.privileges = privileges or BOX_PRIVILEGES[0]
        if self.privileges not in BOX_PRIVILEGES:
            raise ValueError(f"box.privileges is {self.privileges!r}: it takes "
                             f"{' or '.join(BOX_PRIVILEGES)}")
        self.extra_env = tuple(extra_env)
        self.guidelines = (guidelines or "").strip()
        self.pull_credential = pull_credential
        self.feeds = feeds
        #: Whether the command about to run is one of the framework's, set by `handed_to` alone.
        self.hands_feeds = False
        self._image_environment: dict[str, str] | None = None
        self.setup_credential, self.handed = setup_credential, None
        self.ca_file = (ca_file or "").strip()
        #: What the running box was told to trust; None while there is none, or no `ca_file`.
        self.trust: box_ca.Trust | None = None
        # concurrency = 1 for now, so a single-job handle on the instance is fine.
        self._container: str | None = None
        self._host_clone: Path | None = None
        self._repo_path: Path | None = None
        #: The box's own HOME, ASKED once per container (see `_box_home`). `None` = not asked yet,
        #: `""` = asked and unanswerable.
        self._home: str | None = None
        #: What the command currently running has written — the buffer `tail()` reads (C-39). One
        #: per box for the same reason as the handle above: one job at a time.
        self._output = OutputBuffer()
        #: A job's stop (#44), set by `JobRunner.hears` on a job's box only; see `run`.
        self.stop: Stop | None = None
        self._started: Started | None = None  # the last command, while a stop can end it (#455)
        #: The clock the wait before a `docker rm -f` retry is read from (`remove_the_box`), so a
        #: test hands the box its own and waits on none.
        self.sleep: Callable[[float], None] = time.sleep
        #: The clock the limit on a removal still in progress is read from (`remove_the_box`).
        self.clock: Callable[[], float] = time.monotonic
        #: The clone `_start` made for a box that is not up yet, which `prepare` removes when the
        #: start times out: `_start` records the handle only once the box is up.
        self._starting: Path | None = None
        #: The directory `lend_read_only` was handed, mounted read-only at `PRODUCT_MOUNT` when the
        #: box starts; "" when nothing was lent. Per job, like the handles above.
        self.lent = ""
        #: What every command of this box starts with: the job's clean environment, when its project
        #: asks for one (`orchestrator/clean_environment.py`); "" is the image's own.
        self.prologue = ""

    def guidelines_path(self, host_dir: Path) -> str | None:
        """Where the operator's guidelines are readable FROM INSIDE THIS BOX (#318).

        `GUIDELINES_MOUNT` when this box mounted THAT directory, and None otherwise — including
        when the deployment configured one and the box was built without it, because answering
        with a path nothing is mounted at would advertise documents the agent then cannot open.
        The comparison is on the RESOLVED paths: a symlinked or relative spelling of the same
        directory is the same directory, and anything else is a different one.
        """
        if not self.guidelines:
            return None
        try:
            if Path(self.guidelines).resolve() != Path(host_dir).resolve():
                return None
        except OSError:
            return None
        return GUIDELINES_MOUNT

    def lend_read_only(self, host_dir: Path) -> str | None:
        """Mount `host_dir` READ-ONLY in the box this job is about to start, and say where the
        agent opens it: `PRODUCT_MOUNT`.

        ASKED BEFORE `prepare`, because a bind mount is decided at `docker run`: a box that is
        already up cannot be lent anything, and says so with None rather than answering a path
        nothing is mounted at. An OPTIONAL capability, reached by `getattr` like `guidelines_path`
        and `stage_input`: a box from outside this tree that never heard of it lends nothing, and
        the caller says the product's documents could not be read this run."""
        if self._container is not None:
            log.warning("the box %s is already running, so %s cannot be mounted in it — the "
                        "product's documents are not lent to this pass", self._container, host_dir)
            return None
        self.lent = str(host_dir)
        return PRODUCT_MOUNT

    def stage_input(self, *, workspace: Workspace, text: str) -> str | None:
        """Put `text` in a file inside this box, and return the path IN THE BOX (#326).

        The container's half of the capability `worktree.py::stage_input` documents: a command
        reaches a box as one shell string, an argument is capped at 128 KiB by
        `MAX_ARG_STRLEN`, and a project with large documents therefore dies with
        `OSError: [Errno 7] Argument list too long` before the harness starts. A caller stages the
        text and puts a short path on the command line instead.

        `docker cp` RATHER THAN A MOUNT, for `export_home_dir`'s reason: the worker may itself be a
        container issuing commands against the HOST's daemon, so a path it invents is not a path
        the daemon can resolve. And under `/tmp`, never under the workspace — the workspace is the
        bind-mounted clone, and `git add -A` would carry a staged prompt into the pull request.

        An OPTIONAL capability, reached by `getattr`, and deliberately NOT on the
        `@runtime_checkable` `SandboxAdapter`: a method on the port is instantly required of every
        box, including one from an add-on package, and of every double in the suite.

        `None` when there is no box yet or the copy fails — the caller then keeps the command line
        it has."""
        if not self._container:
            return None
        target = f"{_INPUT_DIR}/prompt-{uuid.uuid4().hex}.txt"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                host = Path(tmp) / "prompt.txt"
                host.write_text(text, encoding="utf-8")
                self._quiet_host(["docker", "exec", self._container, "mkdir", "-p", _INPUT_DIR])
                rc, out = self._quiet_host(
                    ["docker", "cp", str(host), f"{self._container}:{target}"],
                    timeout=self._TRANSFER_TIMEOUT)
        except (OSError, ValueError) as exc:  # a box that cannot stage degrades, never crashes
            # `ValueError` for `write_text`'s `UnicodeEncodeError` on a lone surrogate — the same
            # promise the worktree box's half keeps, for the same reason (review of #349).
            log.warning("could not stage %d characters into the box %s (%s)",
                        len(text or ""), self._container, exc)
            return None
        if rc != 0:
            log.warning("could not stage %d characters into the box %s (%s)",
                        len(text or ""), self._container, (out or "").strip()[:160])
            return None
        return target

    def _pull_if_absent(self) -> None:
        """Pull the image, in a step of its own, when the daemon does not hold it.

        ONLY WHEN IT IS ABSENT, which is exactly when `docker run` would have pulled it — so the
        tag a proof was taken against does not move under a project (ADR-0037 D5). WITH THE
        PROJECT'S PULL CREDENTIAL when it declares one; WITHOUT ONE, by the docker client as it
        stands (its own login, as `docker run` uses). Either way under `_PULL_TIMEOUT`, never
        `docker run`'s `_HOST_TIMEOUT`: a new image is a gigabyte, and a limit that cancels the pull
        leaves it absent for the next try. RAISES naming the image, that the pull did not finish and
        what to do, never the secret, before anything else is created: `DaemonTimedOut` when it ran
        out of time, which holds the job instead of pulling again for as long."""
        try:
            if _host(["docker", "image", "inspect", self.image])[0] == 0:
                return
            if self.pull_credential is None:
                rc, said = _host(["docker", "pull", "--quiet", self.image], timeout=_PULL_TIMEOUT)
                pulled, whose = rc == 0, ""
            else:
                from beeverforge.adapters.sandbox.pull import pull

                pulled, said = pull(self.image, self.pull_credential, timeout=_PULL_TIMEOUT)
                whose = (" with the project's pull credential "
                         f"`{self.pull_credential.reference}`")
        except FileNotFoundError:
            raise RuntimeError(f"the box image {self.image!r} could not be looked for: docker is "
                               "not installed in this environment; install its client, then "
                               "resume.") from None
        except subprocess.TimeoutExpired as exc:
            if "pull" not in exc.cmd:
                raise
            raise DaemonTimedOut(
                f"the pull of the box image {self.image!r} did not finish within {_PULL_TIMEOUT} "
                f"s, so no work began; pull it where the worker's daemon runs (`docker pull "
                f"{self.image}`), then resume.", name=self.image) from None
        if not pulled:
            raise RuntimeError(
                f"the pull of the box image {self.image!r}{whose} did not finish, so no work "
                f"began: {_in_its_words(_redact(said))} — check that the daemon answers, that "
                "the image exists and that this login may read it, then resume.")

    def _passthrough(self) -> dict[str, str]:
        """`{name: value}` of what crosses into the box right now: the harness defaults plus this
        project's own `box.env`, deduplicated, only when one ANSWERS.

        Asked again at every call on purpose — the token pool rotates os.environ between execs,
        and a snapshot taken at prepare() would keep exec'ing with a dead credential (the audit
        that made run() re-read _AUTH_ENV_VARS applies to these too).

        THROUGH THE CREDENTIAL STORE (#742). A `box.env` name is a deployment credential, so one
        held in a mounted file crosses as well as a variable does. A harness default is first the
        value this process holds, because the harness adapter puts the token it chose from the
        pool there (`claude_code._apply_token`) and a file must not undo a rotation; the store
        answers for it only when nothing has. The values reach `docker` in its own environment,
        for the `-e NAME` form to read: never on a command line, never in a log.

        A NAME THE STORE REFUSES DOES NOT CROSS AT ALL (review of #822), whatever the variable of
        that name holds: the refusal is the answer, and a variable in its place is the fallback a
        refusal never is. The worktree box withholds the same names (`worktree._scrubbed_env`)."""
        from beeverforge.adapters.credential_store.registry import ENV, look, lookup

        seen: dict[str, str] = {}
        for var in _AUTH_ENV_VARS:
            if var in seen or (found := lookup(var)).refused:
                continue
            # `env:<var>` FIRST, BY ITS REFERENCE: the value this process holds, which is the token
            # the pool rotated to — asked of the store's environment row, so the read says what it
            # is and the sweep over the package holds every other read to the declared store.
            if value := look(f"{ENV}:{var}").value or found.value:
                seen[var] = value
        # A PRODUCT'S BEEVERFORGE KNOWLEDGE TOKEN NEVER CROSSES (ADR-0052 D15), whatever `box.env`
        # names: the framework searches the service before the role runs, so nothing in a box
        # needs one, and a box of one product holding another's could read that product as its
        # role — the worktree box withholds the same names (`worktree._scrubbed_env`)
        from beeverforge.adapters.knowledge_source.service import withheld_from

        withheld = withheld_from(self.extra_env, declared=self.extra_env)
        for var in self.extra_env:
            if var not in seen and var not in withheld and (value := lookup(var).value):
                seen[var] = value
        # A PROJECT THAT NAMES THE FOUNDRY TOKEN IS HANDED ONE THE WORKER MINTS (#1236), when
        # nothing the deployment holds answers for the name: a value the operator supplies is the
        # credential, and a name the store refuses is refused, not replaced by an identity nobody
        # was asked about. Asked at each exec with the rest, so every pass starts on a token that
        # has room. The box is handed the VALUE; it never sees the identity that minted it.
        if (foundry.AUTH_TOKEN_ENV in self.extra_env and foundry.AUTH_TOKEN_ENV not in seen
                and not lookup(foundry.AUTH_TOKEN_ENV).refused
                and (minted := foundry.token())):
            seen[foundry.AUTH_TOKEN_ENV] = minted
        return seen

    def _passthrough_env(self) -> list[str]:
        """Which variable NAMES cross into the box right now — `_passthrough`'s keys."""
        return list(self._passthrough())

    def _client_env(self, passing: dict[str, str]) -> dict[str, str] | None:
        """The environment the `docker` client runs with, so `-e NAME` reads each value
        `_passthrough` resolved; None — inherit as before — when every one is already there."""
        if all(os.environ.get(k) == v for k, v in passing.items()):
            return None
        return {**os.environ, **passing}

    def prepare(
        self, *, repo_path: Path, base_branch: str, branch: str, checkout_existing: bool = False,
        remote_url: str | None = None,
    ) -> Workspace:
        """`_start`, with every host command of the start that does not finish within its bound
        refused in one sentence (`DaemonTimedOut`) rather than raised as `TimeoutExpired` (#608).

        THE WHOLE START, NOT ONLY THE REMOVAL: the probe, the pull, the clone's git, `docker run`
        and the `docker exec` after it all go through `_host`, and a daemon slow enough to miss
        one bound is slow for the next. The leftover's removal is the one step retried
        (`remove_the_box`), because it is the one measured to finish on its own a moment later."""
        safe = branch.replace("/", "-")
        cname = _container_name(self.project, safe)
        self._starting = None
        try:
            return self._start(repo_path=repo_path, base_branch=base_branch, branch=branch,
                               checkout_existing=checkout_existing, remote_url=remote_url)
        except (subprocess.TimeoutExpired, DaemonTimedOut) as exc:
            if self._starting is not None:
                shutil.rmtree(self._starting, ignore_errors=True)
            if isinstance(exc, DaemonTimedOut):
                raise
            step = " ".join(exc.cmd[:2]) if exc.cmd[0] == "docker" else str(exc.cmd[0])
            raise DaemonTimedOut(
                f"the box {cname!r} could not be started: `{step}` did not finish within "
                f"{exc.timeout:g} s, so no work began; check that the Docker daemon answers "
                "(`docker info`), then resume.", name=cname) from None
        finally:
            self._starting = None

    def _start(
        self, *, repo_path: Path, base_branch: str, branch: str, checkout_existing: bool,
        remote_url: str | None,
    ) -> Workspace:
        """See `_materialize_workspace` for the git steps — factored out so the branch topology
        is testable without a docker daemon."""
        safe = branch.replace("/", "-")
        self._repo_path = repo_path
        self.trust = None
        # BEFORE ANYTHING IS MADE, and at every start: the file can change under a running worker
        if self.ca_file and (why := box_ca.problem(self.ca_file)):
            raise box_ca.BoxCaRefused(why)
        self._pull_if_absent()
        # WHERE the clone lives decides whether the box can see it at all. `docker run -v <path>`
        # is resolved by the DAEMON, and under docker-out-of-docker the worker is itself a
        # container: a `mkdtemp()` path exists in the worker and NOT on the host, so Docker
        # creates an empty directory and mounts that. Measured on the compose stack — the worker
        # made /tmp/probe-Eguu and the box saw 0 entries — which means every job would have run
        # against an empty workspace, with the agent asked to implement a ticket in nothing.
        #
        # `BEEVERFORGE_WORK_DIR` is a directory bound at the SAME absolute path on both sides, so a
        # path
        # the worker creates means the same thing to the daemon. Unset is today's behaviour and is
        # correct for a bare-metal worker, which shares a filesystem with its daemon.
        work_dir = (os.environ.get("BEEVERFORGE_WORK_DIR") or "").strip()
        if work_dir:
            Path(work_dir).mkdir(parents=True, exist_ok=True)
        host_clone = Path(tempfile.mkdtemp(prefix=f"beeverforge-{safe}-", dir=work_dir or None))
        self._starting = host_clone
        if work_dir:
            # THE BOX MAY NOT BE THE CORE'S UID (#519). `mkdtemp` makes 0700, and a shared work dir
            # is how a deployment lets a daemon that runs as ANOTHER uid in — a rootless daemon,
            # measured: `docker run` exited 126, `chdir to cwd ("/workspace") ... permission
            # denied`. Its default ACL is inherited, but a new directory's ACL mask is its mode's
            # group bits, `---` for 0700, so the entry reads `#effective:---`. 0770 opens the mask
            # and the group, never "other". `chmod`, not a mode handed to a mkdir, because the
            # umask does not touch it. What this covers is a work dir shared through a DEFAULT
            # ACL. The setgid bit a group-shared work dir hands down is kept (dropping it gives
            # every directory the clone makes the core's own group), but that case also needs the
            # core to run with umask 0002/0007: under 0022 the clone's subdirectories are 0755
            # and the box's `git commit` is still refused.
            os.chmod(host_clone, _SHARED_WORKSPACE_MODE | (host_clone.stat().st_mode & 0o2000))
        base_commit = _materialize_workspace(repo_path=repo_path, host_clone=host_clone,
                                             base_branch=base_branch, branch=branch,
                                             checkout_existing=checkout_existing,
                                             remote_url=remote_url)
        # A LOCAL-FORGE RESUME IN A NEW PROCESS KEEPS THE RULES AT WHERE THE BRANCH LEFT THE BASE
        # (#5): `_materialize_workspace` records no `base_commit` for a rebuilt local branch, and
        # the repository's `base_branch` can have moved since the job started. The merge base is
        # the commit the job was cut from.
        rules_commit = None
        if base_commit is None and checkout_existing:
            from beeverforge.adapters.sandbox.worktree import _is_this_repo, rules_at_fork

            if not remote_url or _is_this_repo(remote_url, repo_path):
                rules_commit = rules_at_fork(host_clone, base_branch, branch)
        # A FRESH BRANCH ALWAYS HAS ITS `base_commit`, forge named or not. One brought back with no
        # forge named has none: the clone's own base may be older than the one it stands on.
        stands = base_commit or (rules_commit if remote_url else None)

        cname = _container_name(self.project, safe)
        # A LEFTOVER WEARING OUR NAME IS DEBRIS, NOT A NEIGHBOUR (#165). The worker dying under an
        # attempt — a deploy's SIGTERM, an OOM kill — orphans the box on the host daemon
        # (docker-out-of-docker: the supervisor dies, its child does not), and the NEXT attempt
        # then collides with the corpse's name and refuses. The refusal below is right for every
        # other cause; for this one it turned a self-healing resume into a second park on the
        # pilot, with the orphan still burning an agent unsupervised. The name is derived from
        # (project, issue) and attempts are serial by construction (single-line floor), so a
        # container wearing it as we start CANNOT be a live sibling. A PROOF is not an attempt and
        # no floor serializes it: its name comes from the key's own branch, and what keeps a
        # second proof of one key off it is the per-key lock `box_probes` takes before it builds
        # a box. Without that lock, a second proof of one key reaches this line wearing the first
        # one's name and removes its live container (#745, read here; the worktree box's twin,
        # its tree removed, was measured). Reattaching is not an option
        # on a non-idempotent box (it may be mid-write on the same branch this attempt will use) —
        # remove it, out loud.
        # An unremovable corpse still refuses below with the daemon's own words
        self._remove_the_leftover(cname, "before starting fresh", at_start=True)
        run_cmd = [
            "docker", "run", "-d", "--name", cname,
            "--cpus", self.cpus, "--memory", self.memory,
            "--network", self.network,
            # AN INIT AS PID 1, BECAUSE `sleep` IS NOT ONE (#532). Every command the agent and the
            # gates run arrives through `docker exec`, and what one of them orphans — git's
            # detached auto-maintenance after a commit or a fetch, measured — is adopted by PID 1,
            # which only an init reaps. The image is the client's (ADR-0037 D1), so the init comes
            # from the daemon, not from anything the image might carry.
            "--init",
            # override any image ENTRYPOINT so the keep-alive command runs as-is
            "--entrypoint", "sleep",
            "-v", f"{host_clone}:{_WORKDIR}", "-w", _WORKDIR,
        ]
        if self.privileges == "reduced":
            run_cmd += ["--cap-drop", "ALL"]
            for capability in _BOX_CAPABILITIES:
                run_cmd += ["--cap-add", capability]
            run_cmd += ["--security-opt", "no-new-privileges"]
        if self.toolbox:
            # READ-ONLY, which bounds the accident rather than the adversary: a process at uid 0
            # inside the box can copy a binary out and run a patched copy, and ADR-0037 says so
            # plainly instead of implying otherwise. What `:ro` buys is that the toolbox one job
            # leaves behind is the toolbox the next job gets.
            run_cmd += ["-v", f"{self.toolbox}:{TOOLBOX_MOUNT}:ro"]
        if self.guidelines:
            # READ-ONLY, and not for the reason the toolbox is: this directory is the same one
            # for every box on the deployment, so a job that could write to it would be writing
            # the next job's rules. What the agent needs is to OPEN a document the index named.
            run_cmd += ["-v", f"{self.guidelines}:{GUIDELINES_MOUNT}:ro"]
        if self.lent:
            # READ-ONLY, and outside `/workspace`: the builder reads the
            # product's requirement and the material it cites, and a write to them fails here,
            # with the mount's own refusal, whatever user the image runs as.
            run_cmd += ["-v", f"{self.lent}:{PRODUCT_MOUNT}:ro"]
        if self.cache_volume:
            run_cmd += ["-v", f"{self.cache_volume}:/cache"]
        if self.ca_file:
            run_cmd += box_ca.mount_args(self.ca_file)
        passing = self._passthrough()
        for var in passing:
            run_cmd += ["-e", var]  # value inherited from the daemon client env
        run_cmd += [self.image, "infinity"]
        client_env = self._client_env(passing)
        rc, out = _host(run_cmd) if client_env is None else _host(run_cmd, env=client_env)
        if rc != 0:
            # NEVER record a handle for a container that was not created. This used to be a bare
            # `_host(run_cmd)` with `self._container = cname` below it regardless, so a refused
            # run — a name collision, a leftover container from a crash, an unpullable image —
            # produced a Workspace that looked fine while every later `docker exec` landed in
            # SOMEBODY ELSE'S container: another client's checkout, cache and network.
            raise RuntimeError(
                f"could not start the box {cname!r} (docker run exited {rc}): "
                f"{_in_its_words(out)}"
                + _NO_INIT_BINARY * any(w in out for w in ("init binary", "catatonit")))
        # A PROJECT THAT CHOSE THE MACHINE'S IDENTITY IS HANDED A TOKEN AND NOT THE IDENTITY
        # (#1236): the box is cut off from the metadata endpoint before anything runs in it, and
        # refused, with no box left behind, when it cannot be.
        if foundry.chosen(self.extra_env) or self.feeds is not None:
            if refusal := cut_off_from_the_metadata_endpoint(cname):
                _host(["docker", "rm", "-f", cname])
                shutil.rmtree(host_clone, ignore_errors=True)
                raise RuntimeError(refusal)
        # THE WRITE IS CHECKED (#172). A client image whose HOME cannot hold a global config (a
        # `HOME=/nonexistent` user, measured 2026-10-20) fails this write, and every later git call
        # in the box is then refused with "detected dubious ownership", exit 128 — which used to
        # read as "nothing to commit" further down. Refuse here, by name, with no box left behind.
        rc, out = _host(["docker", "exec", cname, "git", "config", "--global",
                         "--add", "safe.directory", _WORKDIR])
        if rc != 0:
            refusal = self._safe_directory_refusal(cname, rc, out)
            _host(["docker", "rm", "-f", cname])
            shutil.rmtree(host_clone, ignore_errors=True)
            raise RuntimeError(refusal)
        if self.ca_file:
            rc, out = _host(["docker", "exec", cname, *box_ca.script_args(passing)])
            try:
                self.trust = box_ca.read(rc, out, box=cname)
            except box_ca.BoxCaRefused:
                _host(["docker", "rm", "-f", cname])
                shutil.rmtree(host_clone, ignore_errors=True)
                raise

        self._container, self._host_clone = cname, host_clone
        # A NEW container is a new HOME: the image may differ from the last job's (ADR-0037 D4
        # resolves it per project) and the answer is cached per container, so a stale one would
        # send a session snapshot to a path that does not exist in this box.
        self._home = None
        # `path` is the IN-CONTAINER mount point; `host_path` is the same checkout as the
        # orchestrator sees it (the bind-mounted clone) — what host-side readers must use.
        return Workspace(path=Path(_WORKDIR), host_path=host_clone,
                         branch=branch, base_branch=base_branch, base_commit=base_commit,
                         rules_commit=rules_commit, bases=(stands,) if stands else (),
                         lease=_lease_of(host_clone, branch, checkout_existing))

    #: What git says when the global config it was asked to write cannot be written - the only
    #: answers that make HOME the cause. Anything else (no git in the image, a box that stopped)
    #: is named for what it is: a confident wrong remedy is worse than none (ADR-0020).
    _HOME_WRITE_FAILURES = ("could not lock config file", "$HOME not set")

    def remove_a_leftover(self, branch: str) -> bool:
        """Whether the box of `branch`, left on the host by an attempt whose worker died, was there
        and is gone. For a job that ends without another attempt: the next one removes it as it
        starts (`prepare`), and a card that was skipped has no next one. Seen on a deployment: the
        box of a skipped card, with the database it had started, ran on until somebody looked."""
        return self._remove_the_leftover(_container_name(self.project, branch.replace("/", "-")),
                                         "its card was skipped", at_start=False)

    def _remove_the_leftover(self, cname: str, why: str, *, at_start: bool) -> bool:
        probe_rc, _ = _host(["docker", "inspect", "--format", "{{.Id}}", cname])
        if probe_rc != 0:
            return False
        logs.announce(log, f"BEEVERFORGE: removing the leftover box {cname!r} from an "
                           f"interrupted attempt: {why}", logging.WARNING)
        rm_rc, rm_out = remove_the_box(cname, sleep=self.sleep, at_start=at_start,
                                       clock=self.clock)
        if rm_rc != 0:
            # WHY goes to the trail instead of letting a later collision masquerade as new
            logs.announce(log, f"BEEVERFORGE: could not remove the leftover box {cname!r} "
                               f"({rm_out.strip()[:200]})", logging.WARNING)
        return rm_rc == 0

    def _safe_directory_refusal(self, cname: str, rc: int, out: str) -> str:
        """The one sentence a failed `safe.directory` write refuses with, naming its real cause."""
        words = " ".join((out or "").split())[:200] or "no output"
        what = (f"the box image {self.image!r} could not mark {_WORKDIR} as a safe git directory "
                f"(`git config --global` exited {rc}: {words})")
        if "is not running" in (out or ""):
            return (f"{what} because the box stopped right after it started, so no command can "
                    "run in it; run the image by hand with `docker run --entrypoint sleep "
                    f"{self.image} infinity` to see why it exits.")
        if rc in (126, 127):
            return (f"{what} because the box could not run git, so every git call in the box "
                    "would fail; make sure the image has git on PATH.")
        if not any(w in (out or "") for w in self._HOME_WRITE_FAILURES):
            return (f"{what}, so every git call in the box would be refused; make "
                    f"`git config --global --add safe.directory {_WORKDIR}` succeed in the image.")
        home_rc, home_out = _host(
            ["docker", "exec", cname, "sh", "-c", 'printf "OFHOME:%s\\n" "$HOME"'])
        home = next((ln[len("OFHOME:"):].strip() for ln in (home_out or "").splitlines()
                     if ln.startswith("OFHOME:")), "") if home_rc == 0 else ""
        return (f"{what} because "
                + (f"its HOME {home!r}" if home else "an unreadable HOME")
                + " cannot hold a global git config, so every git call in the box would be "
                "refused; give the image a writable HOME (set `HOME` to a writable directory in "
                "its Dockerfile, or run it as a user whose home directory exists).")

    def harness_path(self, name: str) -> str:
        """An absolute path into the mounted toolbox — never a bare name.

        `PATH` cannot be relied on here: the image is the client's, and a login shell or a
        `/etc/profile.d` snippet reassigns `PATH` before the command runs. An absolute path is also
        what makes the toolbox's integrity mean anything — a checksum over bytes nobody is required
        to execute checks nothing.

        VALIDATED, because the result is executed. `name` comes from the registry's `harness:`
        today, which is operator-owned, but the cost of being wrong is arbitrary execution inside
        the box, so it is checked where it is used rather than trusted from where it came."""
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", name or ""):
            raise ValueError(
                f"{name!r} is not a harness name — expected a bare lowercase binary name like "
                "'claude', 'codex' or 'kimi'"
            )
        return f"{TOOLBOX_MOUNT}/{name}"

    @staticmethod
    def _quiet_host(cmd: list[str], timeout: int = 120) -> tuple[int, str]:
        """`_host`, except a wall is an ANSWER. The transfer methods promise the port they never
        raise; `_host` raises `TimeoutExpired`, and a `docker cp` of a large session is exactly
        where that happens — turning a resumable pause into a failed job for the sake of a
        snapshot nobody would have missed."""
        try:
            return _host(cmd, timeout=timeout)
        except (subprocess.TimeoutExpired, OSError) as exc:
            log.warning("a docker step of the session transfer did not finish (%s) — the resumed "
                        "run will start cold", str(exc)[:160])
            return 1, str(exc)[:200]

    #: `docker cp` of a harness session, and the two probes around it. Ten times `_host`'s default,
    #: because the default was written for `docker run`/`rm` and this one moves bytes.
    _TRANSFER_TIMEOUT = 1200

    def _box_home(self) -> str:
        """The HOME of this box — ASKED, never assumed, because the image is the client's.

        `/root` is right for the images this platform ships and wrong for any image with a
        non-root `USER`, which is what a hardened client image is. Asked once per container
        (`prepare` clears the cache) through the same `_host` call every other docker step uses.

        THE ANSWER IS TAGGED because `_host` returns stdout and stderr interleaved and `printf`
        writes no trailing newline: a client image whose shell says anything on stderr would have
        it glued to the end of the path, and the box would silently stop being able to carry a
        session. The tag makes the answer findable rather than positional."""
        if self._home is not None:
            return self._home
        self._home = ""
        if not self._container:
            return self._home
        rc, out = self._quiet_host(
            ["docker", "exec", self._container, "sh", "-c", 'printf "OFHOME:%s\\n" "$HOME"'])
        answer = next((ln[len("OFHOME:"):].strip() for ln in (out or "").splitlines()
                       if ln.startswith("OFHOME:")), "")
        if rc == 0 and answer.startswith("/"):
            self._home = answer
        else:
            log.warning("the box %s did not answer where its HOME is (%s) — anything that has to "
                        "cross out of it will be skipped",
                        self._container, (out or "").strip()[:120])
        return self._home

    @staticmethod
    def _under_home(home: str, relative: str) -> str:
        """`home/relative`, or "" when `relative` is not a plain relative path.

        It becomes an argument to a copy the orchestrator issues against the client's box; `..`
        would reach outside the harness's own state, and an absolute path would ignore the box's
        HOME entirely. Configuration is not code review — the same rule `harness_path` applies to
        the name it executes."""
        rel = (relative or "").strip()
        if not rel or rel.startswith("/") or ".." in Path(rel).parts:
            log.warning("refusing %r as a path inside the box's HOME — it must be relative and "
                        "must not climb out of it", relative)
            return ""
        return f"{home.rstrip('/')}/{rel}"

    def export_home_dir(self, *, workspace: Workspace, relative: str, dest: Path) -> bool:
        """See the port. `docker cp` rather than a mount, and that is the whole reason this works
        under docker-out-of-docker: the CLIENT of the daemon reads and writes the local side, so
        the bytes land in the WORKER's filesystem. A `-v` path the worker invents is resolved by
        the HOST daemon instead, which creates an empty directory rather than failing — the same
        trap `prepare` documents, measured again in both directions before this was written."""
        home = self._box_home()
        src = self._under_home(home, relative) if home else ""
        if not (self._container and src):
            return False
        # `-d` follows symlinks, so ask for the directory AND that it is not a link: a box whose
        # `projects` is `ln -s /` would otherwise copy the box's whole filesystem out.
        rc, _ = self._quiet_host(["docker", "exec", self._container, "sh", "-c",
                                  f'[ -d "{src}" ] && [ ! -L "{src}" ]'])
        if rc != 0:
            return False  # nothing to take — the harness never wrote it (a cold pass)
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        rc, out = self._quiet_host(["docker", "cp", f"{self._container}:{src}", str(dest)],
                                   timeout=self._TRANSFER_TIMEOUT)
        if rc != 0:
            log.warning("could not take %s out of the box %s (%s)", src, self._container,
                        (out or "").strip()[:160])
            return False
        return dest.is_dir() and not dest.is_symlink()

    def import_home_dir(self, *, workspace: Workspace, src: Path, relative: str) -> bool:
        """See the port. MERGES, via `docker cp <src>/. <box>:<target>` — the trailing `/.` is
        what makes docker copy the CONTENTS into an existing directory instead of nesting the
        source inside it (`projects/projects/…`, where the harness never looks). The target is
        created first so the contents have somewhere to land, and never removed: on a box whose
        HOME belongs to the process rather than to the job, removing it deletes somebody else's
        work."""
        home = self._box_home()
        target = self._under_home(home, relative) if home else ""
        if not (self._container and target and src.is_dir()):
            return False
        self._quiet_host(["docker", "exec", self._container, "mkdir", "-p", target])
        rc, out = self._quiet_host(["docker", "cp", f"{src}/.", f"{self._container}:{target}"],
                                   timeout=self._TRANSFER_TIMEOUT)
        if rc != 0:
            log.warning("could not put %s back into the box %s (%s)", relative, self._container,
                        (out or "").strip()[:160])
            return False
        rc, _ = self._quiet_host(["docker", "exec", self._container, "test", "-d", target])
        return rc == 0

    def run(self, *, workspace: Workspace, command: str, timeout: int,
            on_output: Callable[[str], None] | None = None) -> tuple[int, str]:
        """THE PRODUCTION BOX THREW THE TRANSCRIPT AWAY AT THE WALL, and only the production box.

        This used to end `except subprocess.TimeoutExpired: return timeout_result(command,
        timeout)` — two arguments where the function has always taken three. The worktree passed
        its partial output; the container passed none. So the four-hour wall arrived on the box
        that matters most with the whole stream already discarded, and every reader downstream got
        an empty one: `read_harness([])` correctly refuses to call that an idle agent, which means
        the honest answer to "what was it doing for four hours?" was *nothing can be said* — for
        the one run nobody can re-observe. `run_and_stream` keeps what was written, both boxes,
        one code path.

        `docker exec` IS A LOCAL SUBPROCESS AND THAT IS WHY THIS BOX CAN STREAM. Its stdout is a
        pipe on the worker carrying the container process's output as it is produced, so the
        `streams` trait can honestly answer True here (`registry.BOXES`).

        WHAT KILLING IT DOES AND DOES NOT REACH, said out loud because a reader will assume the
        stronger thing: killing the `docker exec` CLIENT does not stop the process inside the
        container — the daemon owns that one. A JOB'S BOX ENDS IT THERE (#455, `_end`): its
        commands carry a mark of their own, and at the wall, and after an agent's pass, what
        carries it is killed inside the container. On a box with no stop it is bounded, not
        leaked: `cleanup()` issues `docker rm -f`, which takes the whole box with it."""
        assert self._container, "prepare() must be called first"
        # Pass the auth vars PER EXEC (the `-e VAR` pass-through form — value comes from the
        # client env, never the command line). The container's own env was frozen at `docker
        # run`, so without this a token-pool ROTATION (which mutates os.environ between
        # invocations) would silently keep exec'ing with the ORIGINAL token — the lap would
        # burn n identical attempts on one dead credential (audit CRITICAL). Also covers a
        # pool-only deploy where no auth var existed yet at prepare() time.
        env_flags: list[str] = []
        # THE EXTRA ROOTS FIRST, so a name `box.env` passes below wins: docker takes the last
        for name, path in (self.trust.bundles if self.trust else {}).items():
            env_flags += ["-e", f"{name}={path}"]
        fed = package_feeds.for_a_command(self, workspace)
        passing = {**fed, **self._passthrough()}  # a value the operator supplied is theirs
        for var in passing:
            env_flags += ["-e", var]
        # A PASS NEVER OUTLIVES THE TOKEN IT CARRIES (#1236): the harness reads it once, at start.
        timeout, bound = foundry.bound_pass(timeout, passing.get(foundry.AUTH_TOKEN_ENV))
        # A JOB'S `docker exec` CLIENT IN A GROUP OF ITS OWN (#44), as on the worktree box: a
        # person's stop kills the client at once, and `cleanup`'s `docker rm -f` — which `run()`'s
        # `finally` reaches as soon as the pass returns — takes the process inside the container.
        # So this box needs no `TMPDIR` of its own (review of #453): the container's `/tmp` goes
        # with it. The marks are for ending ONE command while the box lives on (#455).
        stop = self.stop
        started = self._started = Started(stop) if stop is not None else None
        for name, mark in (started.env() if started is not None else {}).items():
            env_flags += ["-e", f"{name}={mark}"]
        if stop is not None:
            stop.inside = self._the_job_is_over
        # THE ONE CREDENTIAL `setup:` IS HANDED (#570) goes in by standard input, to this exec alone
        handed: Handed | None = self.handed
        whole = self.prologue + command
        shell = handed.argv(whole) if handed else [whole]
        proc = subprocess.Popen(
                # `sh -c`, NEVER `sh -lc`. A login shell sources the CLIENT IMAGE's /etc/profile
                # and /etc/profile.d/* before the command — arbitrary third-party code running
                # ahead of everything the platform issues, with the harness token already in the
                # environment from the `-e` flags above. Under ADR-0037 the image is the client's,
                # which turns that from an oddity into a credential exposure.
                #
                # It also silently broke the toolbox: Debian's and Alpine's stock /etc/profile
                # ASSIGN PATH unconditionally, so any PATH the framework sets is discarded before
                # the command runs. That is why ADR-0037 D2 addresses the harness by absolute path
                # and why the two land together — fixing only the paths would leave the exposure.
                #
                # `-l` bought nothing: setup:/validate: are client-written strings run in a
                # container whose environment this adapter sets explicitly.
                ["docker", "exec", *env_flags, *(["-i"] if handed else []), "-w", _WORKDIR,
                 self._container, "sh", "-c", *shell],
                stdin=subprocess.PIPE if handed else None,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace", bufsize=1, env=self._client_env(passing),
                **own_group(stop),
        )
        if started is not None:
            started.proc = proc
        with adopted(stop, proc):
            if handed:
                handed.send(proc)
            return foundry.said_at_the_wall(run_and_stream(
                proc, command=command, timeout=timeout, buffer=self._output, on_output=on_output,
                mask=package_feeds.withholding(fed),
                clean=handed.withhold if handed else None,
                end=(lambda: self._end(started)) if started is not None else None,
            ), bound)

    def end_what_it_left(self) -> str:
        """End what the last command left running (#455, `base.run_the_pass`): "" when nothing of
        it is, which is also every box with no stop, else what is wrong."""
        return "" if self._started is None else self._end(self._started)

    def _end(self, started: Started) -> str:
        """End one command on both sides: the `docker exec` client here, and what carries its
        mark inside the container. A box that is no longer running holds nothing to end."""
        if not started.end():
            return "its `docker exec` was still there after it was killed"
        return self._end_inside(_END_THE_COMMAND, f"{COMMAND_VAR}={started.mark}")

    def _the_job_is_over(self) -> bool:
        """End everything the job runs in the container, for a stop that keeps its work (#506):
        the keep must not commit beside it, nor clear a lock it holds."""
        left = self._end_inside(_END_THE_JOB)
        if left:
            log.warning("BEEVERFORGE_JOB_STOP_INSIDE %s — a stop could not confirm that every "
                        "process of the job ended in its container: %s", self._container, left)
        return not left

    def _end_inside(self, script: str, *args: str) -> str:
        """Run one of the two sweeps above in the container: "" when nothing it looks for is left,
        which is also a container that no longer runs, else what is wrong."""
        rc, out = self._docker("exec", self._container, "sh", "-c", script, "sh", *args)
        if rc == 0:
            return ""
        running = self._docker("inspect", "-f", "{{.State.Running}}", self._container)
        if running[0] == 0 and running[1].strip() == "false":
            return ""
        said = " ".join(out.split())[:300] or f"exit {rc}"
        if rc == 3:  # the sweep's own refusal: it looked for nothing, so nothing is known
            return f"nothing could be looked for in the container ({said})"
        return f"the container answered ({said})"

    def setup_left(self, *, workspace: Workspace, handed: Handed) -> str:
        """What still holds the credential `setup:` was handed, or "" (#570)."""
        return left_in_the_container(self._container or "", handed)

    def tail(self) -> list[str] | None:
        """Never None: `docker exec` is a local subprocess and the daemon relays the container
        process's output through its pipe live — which is what `streams=True` claims for this box
        in the registry, and what the docker-backed test in
        `tests/test_the_box_transmits_while_it_runs.py` proves against a real daemon rather than
        against a substituted `Popen`."""
        return self._output.take()

    def diff_paths(self, *, workspace: Workspace) -> list[str] | None:
        # committed changes on the branch vs base (orchestrator commits after execute)
        since = workspace.diff_base_now(lambda commit: self.run(
            workspace=workspace, timeout=60,
            command=f"git merge-base --is-ancestor {shlex.quote(commit)} HEAD")[0] == 0)
        rc, out = self.run(
            workspace=workspace,
            command=f"git diff --name-only {since}..HEAD",
            timeout=60,
        )
        if rc != 0:
            # NONE, NOT `[]` (#251). This row has one more way to fail than its sibling: the
            # `docker exec` may not have run at all, and a container that never answered is the
            # least safe thing to report as a change that touched no files.
            log.warning("could not read the diff of %s against %s (exit %s): %s",
                        workspace.branch, since, rc, out.strip()[:200])
            return None
        return [line for line in out.splitlines() if line.strip()]

    def publish_branch(self, *, workspace: Workspace, remote_url: str | None = None) -> None:
        # commits live in the host-side ephemeral clone; push from the HOST (never the
        # container). Prefer the authenticated bot remote; else the repo's origin URL.
        assert self._host_clone and self._repo_path, "prepare() must be called first"
        target, ambient_env = self._push_door(remote_url)
        # FORCED, BUT ONLY OVER WHAT THIS WORKSPACE SAW (#11) — the worktree box's
        # `publish_branch` says why. This clone is a fresh one per job, so its lease is the only
        # memory of the remote's tip it has.
        #
        # NEVER FROM THE HOST CLONE'S OWN GIT DIRECTORY (#386): the box sees that clone as
        # /workspace, `.git/config` included, and a push run there reads what the job wrote —
        # `insteadOf` sends the push elsewhere, `core.sshCommand` runs on the host. The push goes
        # from a repository the host makes for it, outside the mount (`host_push`).
        #
        # THE CLONE'S `.git` MUST BE THE DIRECTORY THE MATERIALISER MADE: the box can replace it
        # with a symlink or a `gitdir:` file naming another repository on the host. The ambient
        # door keeps the worker's own git configuration, which no mount puts in the box's reach.
        #
        # AND THE BOX IS FROZEN WHILE THE HOST READS IT (review of #403): the container, and
        # anything the job left running in it, lives until `cleanup()`, which comes after this,
        # so a process the job started could plant a link under `objects` after the walk. From
        # `docker pause` (or, where the daemon has no freezer, `docker stop`: `_frozen` says why)
        # until the push's git calls are done, nothing in the box runs. The host reads the clone
        # through its own filesystem, which a paused or stopped container does not hold, and
        # nothing here needs the box running (no `docker exec`). No freeze, no push.
        with self._frozen(workspace.branch) as git_dir:
            pushed = push_from_the_hosts_own_repository(
                git_dir=git_dir, branch=workspace.branch, target=target, run=_host,
                redact=_redact, ambient_env=ambient_env, lease=workspace.lease)
        if workspace.lease is not None:
            workspace.lease = pushed

    def keep_remote_tip(self, *, workspace: Workspace, remote_url: str | None = None) -> str:
        """The remote's tip of the branch, kept on a branch of its own before a push replaces it
        (`host_push.keep_the_remote_tip`, #11) — from the host's own repository, borrowing the
        clone's objects with the box frozen, as the push does."""
        assert self._host_clone and self._repo_path, "prepare() must be called first"
        target, ambient_env = self._push_door(remote_url)
        with self._frozen(workspace.branch) as git_dir:
            kept, workspace.lease = keep_the_remote_tip(
                git_dir=git_dir, branch=workspace.branch, target=target, run=_host,
                redact=_redact, ambient_env=ambient_env)
        return kept

    def bring_the_base(self, *, workspace: Workspace, base: str,
                       remote_url: str | None = None) -> tuple[str, str]:
        """The tip of `base` on the remote, and the commit of it the branch stands on, with their
        objects in the clone (`host_base`, #1303): through the push's door, with the box frozen
        while the host reads the clone, as the push does."""
        from beeverforge.adapters.sandbox.host_base import bring_the_base_in

        assert self._host_clone and self._repo_path, "prepare() must be called first"
        target, ambient_env = self._push_door(remote_url)
        with self._frozen(workspace.branch) as git_dir:
            return bring_the_base_in(
                git_dir=git_dir, branch=workspace.branch, base=base, target=target, run=_host,
                redact=_redact, ambient_env=ambient_env)

    def _push_door(self, remote_url: str | None) -> tuple[str, dict[str, str] | None]:
        """Where this box pushes and the door's environment: the forge's authenticated URL with
        none of its own, else the repository's origin in the worker's own environment (no mount
        puts the worker's HOME in this box's reach). One answer for the push and the keep (#11)."""
        if remote_url:
            return remote_url, None
        return _origin_of(self._repo_path), dict(os.environ)

    @contextmanager
    def _frozen(self, branch: str) -> Iterator[Path]:
        """The clone's git directory, with the box frozen until the caller's git calls are done,
        and refused when it is no longer the directory the materialiser made. The publish comment
        says why; `keep_remote_tip` reads the same objects, so it is frozen too.

        FROZEN MEANS PAUSED, OR ELSE STOPPED (#928). A rootless daemon running without systemd has
        no cgroup manager (`docker info`: CgroupDriver=none), so `docker pause` always fails there
        ("OCI runtime pause failed: freezer not supported"), and every job failed at its push once
        its work was done. The box is then stopped with `docker stop --time 0` and `docker inspect`
        must say it is not running. The guarantee is the same: the box runs with `--init`, so
        stopping it ends its PID namespace and the kernel kills every process the job left behind,
        cgroups or not; nothing runs while the host reads, and `docker start` resumes none of
        them (checked by hand on a rootless daemon: a background loop, `stop -t 0`, no process
        left; `start` then `exec` worked)."""
        if not self._container:
            raise RuntimeError(
                f"push failed: the box for {branch!r} has no container to freeze while "
                "the host reads the job's commits — prepare the box again (run the job again)")
        rc, out = self._docker("pause", self._container)
        if rc == 0:
            how = "paused"
        else:
            cause = f"docker pause exited {rc}: {out.strip()[:300]}"
            stopped = self._stopped()
            if stopped:
                raise RuntimeError(
                    f"push failed: could not freeze the box {self._container} before reading "
                    f"the job's commits ({cause}; {stopped}) — a process the job left running "
                    "could change the repository while the host reads it, so nothing was "
                    "pushed; check that the container is still there and the daemon answers "
                    "(`docker ps -a`), then run the job again")
            how = "stopped"
        try:
            git_dir = self._host_clone / ".git"
            if git_dir.is_symlink() or not git_dir.is_dir():
                raise RuntimeError(
                    f"push failed: {git_dir} is no longer the git directory the box was given "
                    "(the job replaced it with a link or a file) — the job's commits cannot be "
                    "read from it; run the job again")
            yield git_dir
        finally:
            self._thaw(how)

    def image_environment(self) -> dict[str, str]:
        """The variables the image itself sets (`ENV`): what a `%NAME%` in the repository's package
        configuration reads inside this box. Asked once; {} when the image cannot be read."""
        if self._image_environment is None:
            rc, out = self._docker("image", "inspect", "--format", "{{json .Config.Env}}",
                                   self.image)
            try:
                held = json.loads(out) if rc == 0 else None
            except ValueError:
                held = None
            if not isinstance(held, list):
                return {}
            self._image_environment = dict(
                str(entry).partition("=")[::2] for entry in held if "=" in str(entry))
        return self._image_environment

    def _docker(self, *args: str) -> tuple[int, str]:
        try:
            return _host(["docker", *args])
        except (OSError, subprocess.TimeoutExpired) as exc:
            return -1, str(exc)

    def _stopped(self) -> str:
        """Stop the box (`docker stop --time 0`) and confirm it is not running: "" when it is
        stopped, else what went wrong, said as a clause of the refusal."""
        rc, out = self._docker("stop", "--time", "0", self._container)
        if rc != 0:
            return f"docker stop exited {rc}: {out.strip()[:300]}"
        rc, out = self._docker("inspect", "-f", "{{.State.Running}}", self._container)
        if rc != 0:
            return f"docker inspect exited {rc}: {out.strip()[:300]}"
        if out.strip() != "false":
            return f"the box still runs after docker stop (its state reads {out.strip()[:40]!r})"
        return ""

    def _thaw(self, how: str) -> None:
        """`docker unpause` for a box that was paused, `docker start` for one that was stopped,
        after the push. A failure is said and not raised: the branch is pushed, or the push's own
        failure is already on its way out. `cleanup()`'s `docker rm -f` removes the container
        paused, stopped or not; until then a later `docker exec` in it fails, and the command
        logged here frees it."""
        verb, word = ("unpause", "unfreeze") if how == "paused" else ("start", "start")
        rc, out = self._docker(verb, self._container)
        if rc != 0:
            log.warning("could not %s the box %s after the push (docker %s exited %s): %s — it "
                        "stays %s until cleanup removes it; until then a command run in it fails, "
                        "and `docker %s %s` frees it", word, self._container, verb, rc,
                        (out or "").strip()[:200], how, verb, self._container)

    def kept_after_cleanup(self, *, workspace: Workspace) -> Path | None:
        """Nothing (#11): the commits live in the host clone `prepare` made for this job, and
        `cleanup` deletes it with the container, so a branch that was never pushed is gone."""
        return None

    def credentials_in_reach(self, *, named: tuple[str, ...] = ()) -> dict[str, str]:
        """`{name: value}` of every variable a command this box runs can read that may hold a
        credential (#11): exactly what crosses into it (`_passthrough`) — the harness's own model
        credential and the project's `box.env`. Nothing else of the worker's environment reaches
        the box, so `named` (the project's `token_env` names) adds nothing here."""
        return self._passthrough()

    def rebase_onto_base(
        self, *, workspace: Workspace, base: str, remote_url: str | None = None
    ) -> str:
        # "up_to_date" / "rebased" / "conflict" — see the worktree adapter for the contract.
        #
        # NEVER IN THE HOST CLONE (#382): the box sees it as /workspace, `.git` included, so a
        # fetch there met the job's `insteadOf` with the credential in hand, and a hook the job
        # wrote ran on the host at the rebase. The host replays the branch in a repository of its
        # own with the box frozen, as it pushes, and the box moves its own workspace.
        assert self._host_clone and self._repo_path, "prepare() must be called first"
        with said_of_the_rebase():
            target, ambient_env = self._push_door(remote_url)
            with self._frozen(workspace.branch) as git_dir:
                status, commit, onto = rebase_in_the_hosts_own_repository(
                    git_dir=git_dir, branch=workspace.branch, base=base, target=target, run=_host,
                    redact=_redact, ambient_env=ambient_env)
            if status == "rebased":
                bring_the_workspace_to(commit, sandbox=self, workspace=workspace, onto=onto,
                                       git_dir=git_dir, redact=_redact)
        return status

    def cleanup(self, *, workspace: Workspace) -> None:
        """Remove the box and its clone. RAISES `DaemonTimedOut` when the daemon did not remove the
        container, twice (#608), or still says the removal is in progress after
        `REMOVE_PROGRESS_LIMIT` s of waiting here, and only after the clone and the handles are
        gone too: the caller reports the box left on the host, and nothing else of this job is kept
        for it."""
        name, self._container = self._container, None
        self.lent = ""  # the lender gives its directory back; this box mounts it no more
        try:
            if name:
                remove_the_box(name, sleep=self.sleep, at_start=False, clock=self.clock)
        finally:
            if self._host_clone and self._host_clone.exists():
                shutil.rmtree(self._host_clone, ignore_errors=True)
            self._host_clone = None
