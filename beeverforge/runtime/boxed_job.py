"""The program that runs INSIDE the box — whatever the box is.

MOVED OUT OF `runtime/fargate/` AND THAT IS THE WHOLE POINT. Not one of the thirteen symbols here
touches AWS: no boto3, no ECS, no CloudWatch. This is the entrypoint of a BOXED JOB — the same
program whether the box is a Fargate task, a Docker container on the client's own EC2 instance, a
pod in their cluster, or a laptop. Its sibling `fargate/launcher.py` is the vendor half (five of
its six symbols are ECS and CloudWatch) and stays where it is.

THE ADDRESS WAS THE LIE, NOT THE CODE. `runtime/temporal/worker.py` imported `materialize_app_key`
from `beeverforge.runtime.boxed_job`, and `activities.py` imported `BoxConfig` — the box's own
configuration contract — from the same place, on paths that never go near a cloud. Anybody reading
those lines concludes the worker needs Fargate. It does not, and it never did; `default_sandbox()`
answers `container` unless the deployment declares another box in `BEEVERFORGE_SANDBOX`.

The product owner put the principle plainly on 2026-08-06: *"the worker and the job are what
circulate — they have to be entirely local, not least because a client may simply want to bring up
machines (EC2, say) instead of using Fargate."* The code already obeyed it. Only the import path
disagreed, and an import path is what a reader believes.
"""


from __future__ import annotations

import functools
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from beeverforge import former_names, gitcredential, gitowner, gitpin
from beeverforge.adapters.credential_store.patience import a_job_waits
from beeverforge.adapters.sandbox.stopping import Stop

if TYPE_CHECKING:
    from beeverforge.contracts.run import FinishedChange

RESULT_PREFIX = "BEEVERFORGE_RESULT_JSON:"
_DONE = {"pr_open", "merged", "done", "awaiting_prod_approval"}


def _in_its_correlation(fn):
    """Run a box program inside the correlation id the worker handed it (#43), so every job event
    the box writes into its journal carries the id of the action that started the job."""
    @functools.wraps(fn)
    def wrapped(cfg, *args, **kwargs):
        from beeverforge.observability import audit

        correlation = (getattr(cfg, "correlation_id", "")
                       or os.environ.get("BEEVERFORGE_CORRELATION_ID", ""))
        with audit.correlation_scope(correlation):
            return fn(cfg, *args, **kwargs)

    return wrapped


def _entered_with_its_correlation(fn):
    """`main`, whose correlation id is read from the box's environment."""
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        from beeverforge.observability import audit

        with audit.correlation_scope(os.environ.get("BEEVERFORGE_CORRELATION_ID", "")):
            return fn(*args, **kwargs)

    return wrapped


def clone_url(cfg: BoxConfig, *, token: str | None) -> str:
    """The URL that clones this job's repository — ASKED OF THE FORGE PORT, not spelled here.

    THE WELD THIS REPLACED (#162): `https://…@github.com/{repo}.git`, built by hand and blind to
    `BoxConfig.forge_kind`, which has been carried in since the day the box stopped hardcoding its
    provider. A boxed job on an Azure DevOps deployment therefore cloned a github.com URL for a
    repository that lives at `dev.azure.com/{org}/{project}/_git/{repo}` — and Azure's paths nest
    three coordinates where GitHub's take two, so no amount of substituting a host would have
    fixed it. The adapter is the only thing that knows the shape.

    It also cost the GitHub path something: `GH_HOST` was already honoured by the adapter, so a
    GitHub Enterprise deployment cloned from github.com from here while every other read went to
    their own host.

    `token` IS A QUESTION, NOT A VALUE. Truthy means "authenticated, with whatever credential the
    FORGE axis owns" — which is not necessarily this one: `clone_url_for` exists precisely because
    the Azure row refuses an ambient GitHub token, and the box carries a GitHub App token. Falsy
    means NO credential at all, which is what the origin rewrite below needs and what the adapter's
    own `token=None` gives on every vendor.
    """
    from beeverforge.adapters.forge.registry import build_forge, clone_url_for

    project = _project_for(cfg, repo_dir=None)
    if not token:
        # Deliberately NOT `clone_url_for(..., token=None)`: that hands back the ADAPTER's own
        # credential, which is right for cloning and wrong here — this URL exists to be the one
        # the sandboxed agent CANNOT push with.
        return build_forge(project).clone_url(cfg.repo, token=None)
    return clone_url_for(project, cfg.repo, token=token)


def redact(text: str) -> str:
    return re.sub(r"(https://)[^@/\s]+@", r"\1***@", text)


@dataclass
class BoxConfig:
    project: str
    issue: str
    repo: str
    board_owner: str | None = None
    board_number: str | None = None
    #: WHICH provider the job talks to, carried in rather than assumed. The seam was honoured
    #: everywhere except here: the box re-registers its project from the environment, and used to
    #: hardcode `kind="github"` — so a Jira deployment got a correct tracker on the worker and a
    #: GitHub client inside the container. Not a missing provider but a WRONG one, which ADR-0022
    #: calls the most expensive shape a config error takes.
    tracker_kind: str = "github"
    forge_kind: str = "github"
    #: EACH AXIS'S OWN COORDINATES, opaque to the box and carried whole (#162). The kind travelled
    #: and the options did not, which is half a seam: `azure_devops` names an adapter that cannot
    #: be built without an organization and a project, so a box told only the KIND raises where a
    #: box told nothing at all silently cloned the wrong host. Whole rather than
    #: key-by-key because `board_owner`/`board_number` below are GitHub Projects' vocabulary — two
    #: hand-picked keys is how a neutral contract learns one vendor's shape.
    tracker_options: dict[str, str] = field(default_factory=dict)
    forge_options: dict[str, str] = field(default_factory=dict)
    review: bool = True
    resume_handle: str | None = None  # C2: opaque token to resume a prior paused attempt
    spent_turns: int = 0  # cumulative effort already spent on this ticket (ADR-0013 D4)
    decision: str = ""  # a resolved human choice to inject into the agent (a resumed blocker)
    #: #448 slice 4: what is still wrong with the card's last change, which merged, and which
    #: change of the card this box builds — it names the branch (`namespace.job_branch`)
    another_pass: str = ""
    change: int = 0
    #: #742: the prefix of that branch, as the job was started under it; "" the product's own
    branch_prefix: str = ""
    #: K7: what people said on the card since its last ending — `{author, created_at, body}` —
    #: read on the worker (`activities._the_said_env`), handed to the run's brief
    said_since: list = field(default_factory=list)
    #: what the cards this one waited for published in other repositories, a sentence each
    #: (`activities._the_published_env`), handed to the run's brief
    published: list = field(default_factory=list)
    #: the builder names the test that proves each criterion (`activities._the_names_env`)
    names_tests: bool = False
    #: a pass of the job's is out: a pull request found open calls nobody yet
    #: (`activities._the_pass_env`)
    a_pass_is_out: bool = False
    #: how many times the job already tried a service again by itself; None: nobody does
    #: (`RunJobInput.tried_again`, `activities._the_tries_env`)
    tried_again: int | None = None
    #: the project's Tech Lead, when it is a session (`activities._the_session_env`)
    tech_lead: str = ""
    #: the causes the job already ran the card again for, once each; None: it runs none again
    tried_once: list[str] | None = None
    #: the finished change whose pull request is still to open (`activities._the_finished_env`)
    finished: FinishedChange | None = None
    #: #1303: the card is built again from the current base, and whether a run or a conflict pass
    #: may ask for that (`activities._the_start_over_env`)
    starts_over: bool = False
    may_start_over: bool = False
    #: #1324: the job merges in its repository's turn (`activities._the_turn_env`)
    merges_in_turn: bool = False
    #: THE CORRELATION ID OF THE ACTION OR JOB THAT STARTED THIS BOX RUN (#43), so every job event
    #: it writes carries it. Empty for a box launched by no action.
    correlation_id: str = ""


def materialize_app_key(env: dict[str, str], *, dest_dir: Path) -> str | None:
    """Secrets Manager delivers the bot App private key as content (BEEVERFORGE_GH_APP_KEY_CONTENT);
    the token minter wants a file path. Write it out and return the path (or None).

    NO ENTRYPOINT OF THE CORE CALLS THIS ANY MORE (#742). The minter takes the key as content and
    `credentials.app_private_key` reads the content first, through the credential store, so the
    copy this writes is read by nothing here; the worker, the panel and this box stopped making
    it. It stays for an add-on's own entrypoint that still calls it, with the same behaviour."""
    content = env.get("BEEVERFORGE_GH_APP_KEY_CONTENT")
    if not content or env.get("BEEVERFORGE_GH_APP_KEY"):
        return None
    path = dest_dir / "beeverforge-bot.pem"
    # create 0600 atomically (O_EXCL) — never a world-readable window on the private key
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(content)
    os.environ["BEEVERFORGE_GH_APP_KEY"] = str(path)
    return str(path)


def _options(raw: str | None) -> dict[str, str]:
    """A provider's options, as the launcher JSON-encoded them — or `{}`."""
    import json

    if not raw:
        return {}
    try:
        got = json.loads(raw)
    except ValueError:
        print(f"BEEVERFORGE_WARN: could not read provider options ({raw[:60]!r}) — continuing "
              f"without them", flush=True)
        return {}
    return {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}


def _no_identity(options: dict[str, str], axis: str) -> dict[str, str]:
    """`options` WITHOUT an identity declaration — the box never mints from the machine it runs on.

    The worker hands a box the token it minted and the variable it travels in, never the
    declaration (`credentials.box_options`, #373). One that arrives anyway — a launcher older than
    that, a hand-built box — would have the box ask the metadata endpoint of ITS machine from the
    process that runs agent-written code. So it is dropped here, said, and the axis then has only
    what it was handed."""
    from beeverforge.adapters.credential.registry import (
        IDENTITY_CLIENT_ID_OPTION,
        IDENTITY_OPTION,
    )

    if not any(k in options for k in (IDENTITY_OPTION, IDENTITY_CLIENT_ID_OPTION)):
        return options
    print(f"BEEVERFORGE_WARN: the {axis} options this box was handed declare a machine identity; "
          f"a box never mints from the machine it runs on, so the declaration is ignored and the "
          f"{axis} uses only the credential the worker handed it", flush=True)
    return {k: v for k, v in options.items()
            if k not in (IDENTITY_OPTION, IDENTITY_CLIENT_ID_OPTION)}


def config_from_env(env: dict[str, str]) -> BoxConfig:
    missing = [k for k in ("BEEVERFORGE_PROJECT", "BEEVERFORGE_ISSUE", "BEEVERFORGE_REPO")
               if not env.get(k)]
    if missing:
        raise KeyError(f"missing required env: {', '.join(missing)}")
    return BoxConfig(
        project=env["BEEVERFORGE_PROJECT"],
        issue=env["BEEVERFORGE_ISSUE"],
        repo=env["BEEVERFORGE_REPO"],
        board_owner=env.get("BEEVERFORGE_BOARD_OWNER") or None,
        board_number=env.get("BEEVERFORGE_BOARD_NUMBER") or None,
        # `or "github"` is a MIGRATION window, not a preference. A deploy replaces the worker
        # while jobs are in flight, and a box launched by the previous build has neither variable
        # in its environment; it must keep behaving exactly as it did rather than fail on an
        # absent one. An empty string counts as absent — that is what a shell exports for an
        # unset variable, and an empty kind would raise `unknown tracker ''` deep inside the job
        # instead of at the door.
        tracker_kind=env.get("BEEVERFORGE_TRACKER_KIND") or "github",
        forge_kind=env.get("BEEVERFORGE_FORGE_KIND") or "github",
        # JSON, because these are a provider's own vocabulary and the box may not name a single
        # key of it. A malformed map reads as ABSENT rather than raising: the box is the far end
        # of a launch nobody is watching, and failing here loses a run over a variable, where
        # continuing loses at most the options the launcher meant to add.
        tracker_options=_no_identity(_options(env.get("BEEVERFORGE_TRACKER_OPTIONS")),
                                     "tracker"),
        forge_options=_no_identity(_options(env.get("BEEVERFORGE_FORGE_OPTIONS")), "forge"),
        review=env.get("BEEVERFORGE_REVIEW", "true").lower() not in ("0", "false", "no"),
        resume_handle=env.get("BEEVERFORGE_RESUME_HANDLE") or None,
        spent_turns=int(env.get("BEEVERFORGE_SPENT_TURNS") or 0),
        decision=env.get("BEEVERFORGE_DECISION") or "",
        another_pass=env.get("BEEVERFORGE_ANOTHER_PASS") or "",
        change=_a_count(env.get("BEEVERFORGE_CHANGE")),
        # WHAT THE WORKER HANDED, never `BEEVERFORGE_JOB_BRANCH_PREFIX` from this machine's own
        # environment: the job started under one prefix and every pass of it works on that branch
        branch_prefix=env.get("BEEVERFORGE_BRANCH_PREFIX") or "",
        said_since=_said(env.get("BEEVERFORGE_SAID_SINCE")),
        published=_published(env.get("BEEVERFORGE_PUBLISHED")),
        names_tests=env.get("BEEVERFORGE_NAMES_TESTS") == "1",
        a_pass_is_out=env.get("BEEVERFORGE_A_PASS_IS_OUT") == "1",
        starts_over=env.get("BEEVERFORGE_STARTS_OVER") == "1",
        may_start_over=env.get("BEEVERFORGE_MAY_START_OVER") == "1",
        merges_in_turn=env.get("BEEVERFORGE_MERGES_IN_TURN") == "1",
        tried_again=(_a_count(env["BEEVERFORGE_TRIED_AGAIN"])
                     if env.get("BEEVERFORGE_TRIED_AGAIN") else None),
        tech_lead=env.get("BEEVERFORGE_TECH_LEAD") or "",
        tried_once=([c for c in env["BEEVERFORGE_TRIED_ONCE"].split(",") if c]
                    if "BEEVERFORGE_TRIED_ONCE" in env else None),
        finished=_finished(env.get("BEEVERFORGE_FINISHED")),
        correlation_id=env.get("BEEVERFORGE_CORRELATION_ID") or "",
    )


def _finished(raw: str | None) -> FinishedChange | None:
    """The finished change the worker left this box to open a pull request for (#952) — None when
    it sent none, or one that does not read, said in the log: the box then builds, as it did."""
    import logging

    from beeverforge.contracts.run import FinishedChange
    from beeverforge.observability import logs

    if not raw:
        return None
    try:
        return FinishedChange.model_validate_json(raw)
    except ValueError as exc:
        logs.announce(logging.getLogger(__name__),
                      "BEEVERFORGE_WARN: could not read the change left to open "
                      f"({str(exc)[:120]}) — building it again", logging.WARNING)
        return None


def _said(raw: str | None) -> list:
    """What people said on the card since its last ending, as the worker sent it (K7). A value
    that is not a JSON list reads as nothing, said in the log: the run goes on with the card."""
    import json

    if not raw:
        return []
    try:
        found = json.loads(raw)
    except ValueError:
        print("BEEVERFORGE_WARN: BEEVERFORGE_INSTRUCTION_UNREAD the box's "
              "BEEVERFORGE_SAID_SINCE is not JSON — the run is not handed what people said on "
              "the card", flush=True)
        return []
    return [c for c in found if isinstance(c, dict)] if isinstance(found, list) else []


def _published(raw: str | None) -> list[str]:
    """What the cards this one waited for published, as the worker sent it. A value that is not a
    JSON list reads as nothing, said in the log: the run goes on with the card."""
    import json

    if not raw:
        return []
    try:
        found = json.loads(raw)
    except ValueError:
        found = None
    if not isinstance(found, list):
        print("BEEVERFORGE_WARN: BEEVERFORGE_PUBLISHED_UNREAD the box's BEEVERFORGE_PUBLISHED is "
              "not a JSON list — the run is not told which version another repository published",
              flush=True)
        return []
    return [str(x) for x in found if isinstance(x, str)]


def _of_the_change(cfg: BoxConfig) -> dict:
    """`build_runner`'s change number, ONLY for a later change of the card (#448 slice 4), and the
    prefix of its branch, ONLY for a job that started under another than the product's (#742): a box
    building a card's first change calls the runner exactly as every box before it did."""
    change, prefix = getattr(cfg, "change", 0), getattr(cfg, "branch_prefix", "")
    if prefix:
        return {"change": change, "branch_prefix": prefix}
    return {"change": change} if change else {}


def _a_count(raw: str | None) -> int:
    """A non-negative count from the environment — 0 when absent or unreadable, which is a card's
    first change: the name every box launched before #448 slice 4 worked on."""
    try:
        return max(int(raw or 0), 0)
    except ValueError:
        print(f"BEEVERFORGE_WARN: could not read a change number ({str(raw)[:20]!r}) — working "
              f"on the card's first branch", flush=True)
        return 0


def _reaching_the_forge(argv: list[str], *, timeout: int) -> subprocess.CompletedProcess:
    """`argv` run here, its output captured, handed its sign-in by its environment (#744)."""
    command, env = gitcredential.signed(argv)
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout, env=env)


def _clone(cfg: BoxConfig, dest: Path, token: str | None) -> None:
    url = clone_url(cfg, token=token)
    # A REPOSITORY A PERSON OWNS IS SERVED BY ITS OWNER (#893): a refusal is the clone's failure,
    # with its cause and remedy
    try:
        with gitowner.upload_pack(url) as served:
            p = _reaching_the_forge(
                gitpin.argv(["clone", "--no-local", "--no-single-branch", *served, "--", url,
                             str(dest)]),
                timeout=300,
            )
    except gitowner.Refused as exc:
        raise RuntimeError(f"clone failed: {redact(str(exc))}") from exc
    if p.returncode != 0:
        raise RuntimeError(f"clone failed: {redact(p.stderr)}")
    # Strip the embedded bot token from `origin` so the sandboxed agent can't `git push`
    # with it. The framework publishes via an explicit authenticated remote
    # (forge.push_remote()), so the real push is unaffected — this only denies the agent a
    # ready-to-use credentialed remote (defence in depth alongside the scrubbed env + the
    # executor's no-git instruction; #232 pushed a stray branch this way).
    if token:
        subprocess.run(
            gitpin.argv(["-C", str(dest), "remote", "set-url", "--", "origin",
                         clone_url(cfg, token=None)]),
            capture_output=True, text=True, timeout=30,
        )


def _project_for(cfg: BoxConfig, *, repo_dir: Path | None):
    """The project the job runs against, built from what the launcher carried in.

    Pure and shared, because it was written twice — once in `run_boxed` and once in `_register` —
    and both copies hardcoded `kind="github"`. A seam honoured on the worker and abandoned inside
    the box is not a seam; it is the wrong client, authenticating against the wrong host, arriving
    as a permissions error (ADR-0022 §1).

    The forge is stated explicitly rather than left to fall back on the tracker: `forge_kind` and
    `tracker_kind` are separable axes, and a Jira-tracker/GitHub-forge project is the ordinary case
    the contract was designed for.
    """
    from beeverforge.contracts.project import Project, ProviderRef

    # THE LEGACY PAIR IS A FLOOR, NOT A CEILING (#162). A box launched by an older worker carries
    # `board_owner`/`board_number` and no options map at all; one launched by this worker carries
    # the whole map, which already contains those two. Merging in that order means an older
    # launcher keeps working and a newer one is never overridden by a subset of itself.
    legacy: dict[str, str] = {}
    if cfg.board_owner and cfg.board_number:
        legacy = {"board_owner": cfg.board_owner, "board_number": cfg.board_number}
    return Project(
        name=cfg.project,
        repo_path=str(repo_dir) if repo_dir is not None else "",
        tracker=ProviderRef(kind=cfg.tracker_kind, repo=cfg.repo,
                            options={**legacy, **cfg.tracker_options}),
        forge=ProviderRef(kind=cfg.forge_kind, repo=cfg.repo,
                          options={**legacy, **cfg.forge_options}),
        **({"tech_lead": {"mode": cfg.tech_lead}} if cfg.tech_lead else {}),
    )


@_in_its_correlation
def run_boxed(cfg: BoxConfig, *, workdir: Path, token: str | None) -> object:
    """Clone, register the project against the clone, and run the job. Returns a
    RunResult. Kept import-light so the pure helpers above stay unit-testable."""
    from beeverforge.factory import build_runner
    from beeverforge.observability.registry import journal_for
    from beeverforge.paths import events_file
    from beeverforge.registry import ProjectRegistry

    repo_dir = workdir / "repo"
    print("BEEVERFORGE_PHASE: cloning", flush=True)
    _clone(cfg, repo_dir, token)

    # ephemeral registry, isolated to this task
    os.environ["BEEVERFORGE_REGISTRY"] = str(workdir / "registry.yaml")
    reg = ProjectRegistry()
    reg.add(_project_for(cfg, repo_dir=repo_dir))
    project = reg.get(cfg.project)
    # stream events to stdout (→ CloudWatch) so the remote job is never silent
    events = journal_for(events_file(project, cfg.issue), live=True)
    print("BEEVERFORGE_PHASE: running", flush=True)
    runner = build_runner(
        project, cfg.issue, sandbox="worktree", image="", review=cfg.review, events=events,
        stop=Stop(), **_of_the_change(cfg),
    )
    runner.a_watch_follows = True       # a box is a job's
    result = runner.run(cfg.issue, resume_handle=cfg.resume_handle,
                        spent_turns=cfg.spent_turns, decision=cfg.decision,
                        **({"another_pass": cfg.another_pass} if cfg.another_pass else {}),
                        **({"said_since": cfg.said_since} if cfg.said_since else {}),
                        **({"published": cfg.published} if cfg.published else {}),
                        **({} if cfg.tried_again is None else {"tried_again": cfg.tried_again}),
                        **({} if cfg.tried_once is None else {"tried_once": cfg.tried_once}),
                        **({"a_pass_is_out": True} if cfg.a_pass_is_out else {}),
                        **({"finished": cfg.finished} if cfg.finished else {}),
                        starts_over=cfg.starts_over, may_start_over=cfg.may_start_over,
                        merges_in_turn=cfg.merges_in_turn,
                        names_tests=cfg.names_tests)
    # Stamp WHICH A/B ARM this run was in (ADR-0017's gate). Stamped here rather than inside the
    # runner because `run()` returns from a dozen paths; one place at the boundary can't be
    # forgotten by a new early return. See RunResult.knowledge. Guarded because this runs AFTER
    # the ticket's work is done: an exception here would turn a finished job into a box failure,
    # which is an absurd way to lose a run over a dashboard column.
    try:
        result.knowledge = runner.knowledge_arm()
    except Exception as exc:  # noqa: BLE001 — a DASHBOARD dimension must never fail a finished run
        # The A/B loses this ticket. Never worth failing a run that worked, always worth saying.
        print(f"BEEVERFORGE_WARN: could not record the knowledge arm "
              f"({str(exc)[:120]})", flush=True)
    return result


def _register(cfg: BoxConfig, workdir: Path, token: str | None):
    """Clone the repo + register the project ephemerally; return the Project."""
    from beeverforge.registry import ProjectRegistry

    repo_dir = workdir / "repo"
    _clone(cfg, repo_dir, token)
    os.environ["BEEVERFORGE_REGISTRY"] = str(workdir / "registry.yaml")
    reg = ProjectRegistry()
    reg.add(_project_for(cfg, repo_dir=repo_dir))
    return reg.get(cfg.project)


def _told_the_declared_checks(forge, project):
    """`forge`, told the checks the manifest in this box's own clone declares a place for the
    findings of (#1205) — the worker tells its forge the same, and this box builds its own.

    A MANIFEST THAT CANNOT BE READ IS SAID, AND THE CHECKS ARE READ AS BEFORE: a declared check
    then holds as one with no failure log, which is what it did before the declaration existed —
    never a dead box over a declaration it cannot see."""
    from beeverforge.contracts.checks import reads_findings, tell_declared_checks
    from beeverforge.loader import load_manifest

    if not reads_findings(forge):
        return forge  # nothing to tell a forge that cannot read findings, and no manifest read
    try:
        manifest = load_manifest(project, repo_root=Path(project.repo_path))
    except Exception as exc:  # any unreadable manifest is the same answer here
        print(f"BEEVERFORGE_WARN: could not read the project's declared checks "
              f"({str(exc)[:160]}) — reading its checks as before", flush=True)
        return forge
    return tell_declared_checks(forge, manifest)


@_in_its_correlation
def run_ci_repair(cfg: BoxConfig, *, workdir: Path, token: str | None, human: bool = False):
    """One repair pass on the existing branch, pushed to the same PR. Runs INSIDE the task — it
    has gh + creds + the clone. The durable workflow drives the bounded loop.

    TWO CALLERS, ONE MACHINE. On a red CI (ADR-0004) it pulls the failing logs and asks the
    executor to fix the build. On a human `adjust` (#68) the prose is already in the environment —
    a person's review comment, framed as one by the workflow — and NO log is fetched: a green PR
    has no failed logs to read, and the fetch would be a wasted forge call in the best case and a
    misleading empty string in the worst."""
    import json

    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.contracts.review_threads import GivenThread
    from beeverforge.factory import build_runner
    from beeverforge.observability.registry import journal_for
    from beeverforge.paths import events_file
    from beeverforge.review import threads
    from beeverforge.runtime.pass_room import around_a_pass
    from beeverforge.runtime.repairable import what_to_repair

    project = _register(cfg, workdir, token)
    events = journal_for(events_file(project, cfg.issue), live=True)
    pr = os.environ.get("BEEVERFORGE_PR", "")
    if human:
        ci_log = os.environ.get("BEEVERFORGE_ADJUST_TEXT", "")
        given = tuple(GivenThread.model_validate(t) for t in json.loads(
            os.environ.get("BEEVERFORGE_ADJUST_THREADS") or "[]"))
    else:
        # THE SAME GATE THE WORKER ASKS, INSIDE THE BOX TOO (#184). This fetched its own log and
        # ran the agent whatever came back, an empty string included — the blind repair, on the
        # one door the worker's check does not cover once the task is launched. No pull request
        # named is the same answer as no failure shown: nothing is launched on a guess.
        held, ci_log = what_to_repair(
            lambda: _told_the_declared_checks(build_forge(project, token=token), project),
            cfg.issue, pr)
        if held is not None:
            print("BEEVERFORGE_PHASE: ci-repair (nothing to repair)", flush=True)
            return held
        # the open review threads, as the worker puts them beside a local box's log (#1271)
        handed = threads.beside(ci_log, lambda: build_forge(project, token=token), pr,
                                around=lambda: around_a_pass(project, cfg.issue))
        ci_log, given = handed.words, handed.given
    print(f"BEEVERFORGE_PHASE: {'adjust' if human else 'ci-repair'}", flush=True)
    runner = build_runner(
        project, cfg.issue, sandbox="worktree", image="", review=cfg.review, events=events,
        stop=Stop(), **_of_the_change(cfg),
    )
    runner.a_watch_follows = True
    return runner.repair_ci(
        cfg.issue, ci_log, pr_url=pr, human=human, **({"given": given} if given else {}),
        **({"said_since": cfg.said_since} if cfg.said_since else {}),
        **({"may_be_old": True} if os.environ.get("BEEVERFORGE_MAY_BE_OLD") == "1" else {}),
        **({"conflict": True} if os.environ.get("BEEVERFORGE_CONFLICT") == "1" else {}),
        **({"main_in": True} if os.environ.get("BEEVERFORGE_MAIN_IN") == "1" else {}))


def run_after_main(cfg: BoxConfig, *, workdir: Path, token: str | None):
    """A card that waits for the main line, run on today's (`JobRunner.after_main`): the clone and
    the project's commands, and no agent."""
    from beeverforge.factory import build_runner
    from beeverforge.observability.registry import journal_for
    from beeverforge.paths import events_file

    project = _register(cfg, workdir, token)
    print("BEEVERFORGE_PHASE: after-main", flush=True)
    runner = build_runner(
        project, cfg.issue, sandbox="worktree", image="", review=False, stop=Stop(),
        events=journal_for(events_file(project, cfg.issue), live=True), **_of_the_change(cfg))
    runner.a_watch_follows = True
    return runner.after_main(cfg.issue, os.environ.get("BEEVERFORGE_PR", ""),
                             _decided_from(os.environ.get("BEEVERFORGE_DECIDED_FROM")) or {})


@_in_its_correlation
def run_conflict_pass(cfg: BoxConfig, *, workdir: Path, token: str | None):
    """Put the open pull request's branch on its latest base, INSIDE the task (#1303): one builder
    pass on what conflicts, the gates, the review."""
    from beeverforge.factory import build_runner
    from beeverforge.observability.registry import journal_for
    from beeverforge.paths import events_file

    project = _register(cfg, workdir, token)
    events = journal_for(events_file(project, cfg.issue), live=True)
    decided = _decided_from(os.environ.get("BEEVERFORGE_DECIDED_FROM"))
    print("BEEVERFORGE_PHASE: conflict", flush=True)
    runner = build_runner(
        project, cfg.issue, sandbox="worktree", image="", review=cfg.review, events=events,
        stop=Stop(), **_of_the_change(cfg),
    )
    runner.a_watch_follows = True
    return runner.settle_a_conflict(cfg.issue, os.environ.get("BEEVERFORGE_PR", ""),
                                    auto=os.environ.get("BEEVERFORGE_CONFLICT") == "auto",
                                    decided_from=decided, may_start_over=cfg.may_start_over,
                                    in_turn=cfg.merges_in_turn,
                                    unread=os.environ.get("BEEVERFORGE_UNREAD") == "1")


@_in_its_correlation
def run_review_pass(cfg: BoxConfig, *, workdir: Path, token: str | None):
    """Read the open pull request again and publish a fresh verdict — a person asked (#181).

    THE ONE PASS IN THIS FILE THAT WRITES NOTHING. It needs the clone and the credential like the
    others, and unlike the others it runs no agent, no `setup:` and no push.

    `review=True` REGARDLESS OF `cfg.review`. That flag says whether a NEW job reviews what it
    builds; this box exists because somebody asked for a review, and honouring the flag here would
    answer a pressed button with silence."""
    import json

    from beeverforge.contracts import ReviewResult
    from beeverforge.factory import build_runner
    from beeverforge.observability.registry import journal_for
    from beeverforge.paths import events_file

    project = _register(cfg, workdir, token)
    events = journal_for(events_file(project, cfg.issue), live=True)
    pr = os.environ.get("BEEVERFORGE_PR", "")
    first = os.environ.get("BEEVERFORGE_FIRST_READ", "")    # the factory corrected it since
    asked = json.loads(os.environ.get("BEEVERFORGE_ASKED_SINCE") or "[]")   # by people, since
    kept = json.loads(os.environ.get("BEEVERFORGE_KEPT_REVIEW") or "null")   # decide only
    print("BEEVERFORGE_PHASE: review", flush=True)
    return build_runner(
        project, cfg.issue, sandbox="worktree", image="", review=True, events=events,
        stop=Stop(), **_of_the_change(cfg),
    ).review_pr(cfg.issue, pr_url=pr,
                decided_from=_decided_from(os.environ.get("BEEVERFORGE_DECIDED_FROM")),
                **({"said_since": cfg.said_since} if cfg.said_since else {}),
                **({"first": first} if first else {}),
                **({"asked": asked} if asked else {}),
                **({"kept": ReviewResult.model_validate(kept["review"]),
                    "kept_commit": kept["commit"]} if kept else {}))


def _decided_from(raw: str | None) -> dict | None:
    """What the first merge decision read, as the worker handed it to a re-review (K8) — or None
    when nothing was handed or it does not read as a JSON object: the re-review then decides
    nothing again, and the person merges, as before."""
    import json

    if not raw:
        return None
    try:
        found = json.loads(raw)
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


@_in_its_correlation
def run_promotion(cfg: BoxConfig, phase: str, *, workdir: Path, token: str | None):
    """Run the post-merge promotion INSIDE the task (it has gh + creds + the cloned repo's
    manifest — the worker has none of those). phase=staging observes staging → parks;
    phase=release tags prod + observes (H12)."""
    from beeverforge.factory import build_promotion_runner

    project = _register(cfg, workdir, token)
    runner = build_promotion_runner(project, cfg.issue)
    waited = os.environ.get("BEEVERFORGE_PROMOTION_WAITED", "")
    runner.waited = int(waited) if waited.isdigit() else None
    ref = f"#{cfg.issue.lstrip('#')}"
    if phase == "release":
        return runner.release_prod(
            ref,
            version=os.environ["BEEVERFORGE_RELEASE_VERSION"],
            approver=os.environ["BEEVERFORGE_RELEASE_APPROVER"],
            comment=os.environ.get("BEEVERFORGE_RELEASE_COMMENT", ""),
        )
    return runner.promote(ref)


def _emit(result) -> None:
    """The ONE contract line the host parses out of the logs."""
    print(RESULT_PREFIX + result.model_dump_json(), flush=True)


def forge_credential_of(carried) -> str | None:
    """The forge credential this box runs with: the project's own resolution, then what the
    deployment can mint for its vendor — and no pair of this file's own in between (#101).

    This read `forge_token_for(carried) or forge_token() or deployment_forge_token(carried)`, and
    the middle step bought GitHub nothing — `forge_token_for` already ends in the pair for the row
    that names no variable — while it handed the pair to every row that names one (a
    `forge.gitlab` add-on with `env="GITLAB_TOKEN"`, measured in the review of
    openfactory-core#1142) and to a row with a resolution of its own. One resolution, the axis's;
    nothing after a refusal (#822), since both steps refuse on their own."""
    from beeverforge.credentials import deployment_forge_token, forge_token_for

    return forge_token_for(carried) or deployment_forge_token(carried)


def _what_stopped_it(exc: Exception):
    """The stop of a box that raised, with the class of what it said. THE RESULT IS EMITTED WHATEVER
    THIS MANAGES: an install too broken to read it still says that the box failed."""
    from beeverforge.contracts import stop as stops

    stop = stops.of(stops.BOX_FAILED)
    try:
        from beeverforge.techlead.classify import typed

        return typed(stop, str(exc))
    except Exception as unread:  # noqa: BLE001 — said, and the stop stands without its class
        print(f"BEEVERFORGE_WARN: what the box failed on could not be read "
              f"({type(unread).__name__}) — its result says that it failed", flush=True)
        return stop


@_entered_with_its_correlation
@a_job_waits()  # a store that is away when the box reads a credential is waited for
def main() -> int:
    from beeverforge.contracts import JobState, RunResult

    # A BOX'S ENVIRONMENT IS SET BY WHOEVER STARTS IT (#264): the worker composes it under the new
    # names, but a task definition a 0.7 deployment wrote for its own cloud box carries the old
    # ones. Read under the new names before anything reads the environment, and gone from it
    # before the agent's process inherits it.
    former_names.warn(former_names.carry_over())
    issue = os.environ.get("BEEVERFORGE_ISSUE", "")
    try:
        cfg = config_from_env(dict(os.environ))
        # DETERMINISTIC workdir (C2, audit HIGH): the agent CLI keys its session transcripts by
        # the working directory's PATH. A random mkdtemp per container meant a resumed run's cwd
        # never matched the paused run's, so a restored session could not be found by --resume.
        # The task runs ONE job in an ephemeral container, so a fixed per-job path is collision-
        # free and makes pause-container and resume-container cwds identical.
        tag = f"beeverforge-box-{cfg.project}-{cfg.issue.lstrip('#')}"
        workdir = Path(tempfile.gettempdir()) / tag
        workdir.mkdir(parents=True, exist_ok=True)
        # NO KEY IS WRITTEN INTO THE WORKDIR (#742). `materialize_app_key` copied an App key handed
        # over as content into a file here for a minter that wanted a path; the minter takes the
        # content (`credentials.app_private_key` reads it first), so the copy was read by nothing.
        # PER PROJECT NOW, AND THE THING THAT BLOCKED IT IS GONE. This comment used to say the box
        # could not resolve the forge credential per project because `BoxConfig` carried no
        # `token_env` — so a call to `forge_token_for` would silently fall back to the same
        # process-wide value while reading as if it had asked, which is worse than the gap. #162
        # made the box carry each axis's OPTIONS whole, and `token_env` lives in them, so the
        # question is answerable here for the first time.
        #
        # THE PROJECT OBJECT DOES NOT NEED THE CLONE. `_project_for(cfg, repo_dir=None)` is built
        # from what the launcher carried in — the same object `clone_url` already asks — so the
        # chicken-and-egg the old comment described was about a different function.
        #
        # WHAT IS STILL A GAP, and it is deployment configuration rather than code: the variable a
        # project NAMES has to actually reach the container. `forge_token_for` logs a warning when
        # it names one and finds it empty, which is the honest failure — a 401 that says which
        # variable was expected beats a 401 that says nothing.
        # …AND NOTHING AFTER A REFUSAL (#822): the deployment's pair and the mint are the steps
        # after the project's own reference, so a refused one is answered by neither.
        # AND NO PAIR OF THIS FILE'S OWN (#101): `forge_credential_of` says why.
        carried = _project_for(cfg, repo_dir=None)
        token = forge_credential_of(carried)
        phase = os.environ.get("BEEVERFORGE_PROMOTE_PHASE")
        if os.environ.get("BEEVERFORGE_REVIEW_PASS"):
            # BEFORE the repair branch, and that ordering is the guard: a re-review must never be
            # dispatched as a repair, which would run an agent and push on a pull request whose
            # owner asked only to have it read.
            result = run_review_pass(cfg, workdir=workdir, token=token)
        elif os.environ.get("BEEVERFORGE_AFTER_MAIN"):
            result = run_after_main(cfg, workdir=workdir, token=token)
        elif os.environ.get("BEEVERFORGE_CONFLICT") in ("auto", "person"):
            # BEFORE the repair's, whose flag it carries too for a box older than this pass
            result = run_conflict_pass(cfg, workdir=workdir, token=token)
        elif os.environ.get("BEEVERFORGE_CI_REPAIR") or os.environ.get("BEEVERFORGE_ADJUST"):
            result = run_ci_repair(cfg, workdir=workdir, token=token,
                                   human=bool(os.environ.get("BEEVERFORGE_ADJUST")))
        elif phase:
            result = run_promotion(cfg, phase, workdir=workdir, token=token)
        else:
            result = run_boxed(cfg, workdir=workdir, token=token)
    except Exception as exc:
        # ALWAYS emit a contract result. A crash with no RESULT line is invisible to the
        # host — it looks like an infra fault and triggers 5 fresh (paid) re-runs. A
        # returned FAILED result makes the activity succeed-with-failure: visible, no
        # rerun, no lost signal (engineering.md #1). Redacted so no token leaks.
        _emit(RunResult(
            ticket_id=f"#{issue.lstrip('#')}" if issue else "?",
            state=JobState.FAILED,
            note=f"box failed: {redact(str(exc))}",
            stop=_what_stopped_it(exc),
        ))
        return 1
    _emit(result)
    return 0 if result.state.value in _DONE else 1


if __name__ == "__main__":
    sys.exit(main())
