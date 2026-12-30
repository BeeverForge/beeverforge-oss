"""The project manifest — `.beeverforge/project.yaml`.

This is the project's *plug* into the framework contract (ADR-0001 D-1/D-3). The
framework owns the shape (which slots exist, which are required); the project
fills it in. Nothing project-specific lives in the framework — it all lives here,
versioned inside the project repo.
"""

from __future__ import annotations

import logging
import re
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from beeverforge.contracts.review_threads import ResolveReviewThreads
from beeverforge.contracts.state import RiskLevel

# A typo in `.beeverforge/project.yaml` must FAIL LOUD, not silently apply a default — a dropped
# `max_cost:`/`repair_attempts:` is exactly the kind of "surprise" that lets a runaway job or a
# mis-scoped merge through unnoticed. `extra="forbid"` turns any unknown key into a load error
# the moment the manifest is parsed (in the Fargate task, before any agent runs). (D-1/D-3)
_STRICT = ConfigDict(extra="forbid")
_STRICT_BY_NAME = ConfigDict(populate_by_name=True, extra="forbid")

DEPLOYMENT_ROLE_PREFIX = "deployment."


def _refuse_deployment_roles(value: dict[str, object]) -> dict[str, object]:
    reserved = sorted(str(k) for k in value if str(k).startswith(DEPLOYMENT_ROLE_PREFIX))
    if reserved:
        raise ValueError(
            f"validate role(s) {', '.join(reserved)} start with `{DEPLOYMENT_ROLE_PREFIX}`, which "
            "is reserved for gates the deployment's gate overlay adds; declare a role of your own "
            "under `validate:` instead")
    return value


class DocRoles(BaseModel):
    """Docs are addressed by *role*, not by location (ADR-0001 D-9).

    Each field is a glob the framework resolves inside the project repo. A project
    keeping ADRs in `decisions/` just points `constraints` there. Absent roles are
    fine (optional), but absence has a price: a stronger human gate.
    """

    model_config = _STRICT

    # ADRs — the constitution: each one inlined newest first under the operator's prompt budget,
    # and every one not inlined named by path in the prompt (ADR-0056)
    constraints: str | None = None
    #: WHERE THE DESIGN RECORDS ARE WHEN NOT IN THIS REPOSITORY (T7): `context` — the product's
    #: context repository keeps them, in the folder its `product.yaml` declares, and every pass
    #: reads them from the product's material it is lent (the ones the card cites whole, the others
    #: named). Written by `beeverforge records move`, which drops `constraints` in the same change.
    #: Unset: `constraints` says where they are, as always.
    records: Literal["context"] | None = None
    architecture: str | None = None  # large; pulled on demand via the derived index
    guidelines: list[str] = Field(default_factory=list)  # small; the executor's manual
    #: THE PROJECT'S SIZE RULE (#1146): a document in the repository that says how large one
    #: ticket may be. Declared, it is binding on the sizer and the planner and is rendered ahead
    #: of the built-in INVEST wording; absent, sizing is exactly as before.
    size_rule: str | None = None
    #: The number `_plan_gate` holds the planner's `- lines: N` estimate to. Without it the rule
    #: binds the sizer and the planner's own SPLIT verdict, but no plan is held on a count.
    size_rule_max_lines: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _a_limit_belongs_to_a_rule(self) -> DocRoles:
        # A number with no rule is a typo or a half-done edit, and it would be ignored silently:
        # nothing reads the limit unless a rule is named.
        if self.size_rule_max_lines is not None and not self.size_rule:
            raise ValueError(
                "docs.size_rule_max_lines is set but docs.size_rule is not: the limit is read only "
                "with a rule, so name the rule's document in docs.size_rule, or remove the limit")
        return self


class ComponentDocs(BaseModel):
    model_config = _STRICT

    architecture: str | None = None


class Component(BaseModel):
    """A stack-homogeneous area of the repo (ADR-0001 D-6).

    front/back/devops are not different agents — they are different manuals +
    permissions + risk that the same worker wears depending on what the diff
    touches. IaC is just a component with a terraform stack and risk=high.
    """

    model_config = _STRICT_BY_NAME

    path: str  # glob; used to map a diff back to the components it touched
    stack: str  # references a framework preset (python/node/terraform/...)
    # YAML key is `validate:`; the attribute is `validation` to avoid shadowing
    # pydantic's BaseModel.validate.
    validation: dict[str, str | Gate] = Field(default_factory=dict, alias="validate")
    guidelines: list[str] = Field(default_factory=list)
    docs: ComponentDocs = Field(default_factory=ComponentDocs)
    risk: RiskLevel = RiskLevel.NORMAL

    @field_validator("validation")
    @classmethod
    def _no_deployment_role(cls, value: dict[str, object]) -> dict[str, object]:
        return _refuse_deployment_roles(value)


class Environment(BaseModel):
    """A deploy target the framework observes (ADR-0001 D-12). The pipeline deploys;
    the framework only reads status + probes health.

    A STAGE OF THE PROMOTION CHAIN DECLARES `deploy_ref`, `health_url`, OR BOTH — with neither
    there is nothing to observe, and the manifest is refused when it loads (#501,
    `Manifest._every_stage_of_the_chain_is_observed`). On a project whose CI reads no deploy at
    all (`ci: none`) `deploy_ref` is read by nobody, so there a stage needs `health_url` (#518,
    `Manifest._a_stage_no_ci_reads_is_probed`). An environment the chain does not walk may carry
    only a `url:`."""

    model_config = _STRICT

    #: Where a MACHINE checks: probed with a GET, and only its status code is read.
    health_url: str | None = None
    #: Where a PERSON looks: the address a human is sent to when asked to confirm the change is
    #: right. Rendered to people and never fetched.
    #:
    #: NOT `health_url`, and the distinction is the whole point (#122). A health endpoint is a
    #: probe target — `/api/v1/health`, a 200 and a JSON body — and sending somebody there to
    #: validate a feature is sending them to the wrong page. The pilot's own staging deploy has
    #: both: it smoke-tests `https://stg.example.com/api/v1/health` and the thing a person needs
    #: to open is `https://stg.example.com`.
    url: str | None = None
    #: The DEPLOYMENT ENVIRONMENT's own name at the provider (a GitHub environment, an Azure
    #: Pipelines environment) whose status is read. Not a workflow file — that was in this
    #: repository's own example for months.
    deploy_ref: str | None = None
    #: WHO confirms this stage is right. `product` means a person is asked to look at it before
    #: the change goes any further (#122).
    #:
    #: A `Literal`, NOT AN OPEN STRING — the process audit (2026-08-17) caught the first cut
    #: taking any text and comparing `== "product"` downstream, so `validate_with: Product` (a
    #: typo) silently meant "nobody is asked": the exact silent-disable this field's own card was
    #: opened to kill. The schema is strict about KEYS everywhere; a value that changes who gets
    #: asked deserves the same loud refusal.
    #:
    #: Optional, and the default is what matters more than the field: with nothing declared, the
    #: LAST pre-production stage is the one somebody is asked to confirm. A shop whose flow ends
    #: at staging declares no production at all, so before this the only validation loop in the
    #: platform — the one behind the production gate — was reachable exclusively by the projects
    #: that least needed it.
    validate_with: Literal["product"] | None = None


class PostMergeDeploy(BaseModel):
    """Configures the post-merge deploy WATCH (ADR-0005). The project's own CI runs the
    deploy (e.g. a `deploy` workflow that fires on push to main); the platform only observes
    that run on the merge commit and reports its outcome. Watching NEVER gates the floor — a
    ticket is done at merge; this runs async and can only notify. Opt-in per project."""

    model_config = _STRICT

    workflow: str  # the deploy workflow's file/name, matched via `gh run list --workflow`
    env: str = "dev"  # label for notifications ("dev deploy ok"); no behavioural effect
    #: Where a PERSON looks once this deploy is green — and the reason this field exists at all
    #: (#122). The operator asked, before his first merge: *"a deploy to staging happens, and I
    #: have not seen anywhere that picks up the staging domain so somebody can be asked to
    #: validate it"*. He was right: the outcome was reported as a CI run URL, which tells a
    #: reviewer whether the pipeline was green and nothing about whether the product is right.
    #:
    #: ON THIS OBJECT AND NOT ONLY ON `Environment`, because this is the lever most repositories
    #: can actually use. Observing an `Environment` needs the provider to RECORD a deployment —
    #: a GitHub environment, an Azure Pipelines environment — and a repository that simply
    #: deploys from a workflow records none at all (measured on the pilot's: 0 deployments, 0
    #: environments, and a working staging site). Putting the address only where the chain lives
    #: would have offered it exclusively to the shops that need it least.
    #:
    #: Empty means nobody is sent anywhere, and the message says the deploy is green WITHOUT
    #: inventing a place to look.
    url: str = ""
    # Bounded [1, 720] min: 0 would fire an instant spurious "timeout"; a week-long watch at the
    # 1-min deploy poll would itself hit Temporal's history-event ceiling (~day 3) — same class
    # of bug as the merge-watch. 12h is plenty to observe any real deploy.
    timeout_minutes: int = Field(30, ge=1, le=720)


class PreflightConfig(BaseModel):
    """The pre-Fargate sizing gate (ADR-0013 D2): an INVEST judgment on the ticket TEXT plus a
    read-only blast-radius estimate over the worker's cached checkout — BEFORE any task spin-up.
    `enabled: false` is the kill-switch (jobs run exactly as before); `code_check: false` keeps
    the cheap text layer but skips the repo exploration."""

    model_config = _STRICT

    enabled: bool = True
    code_check: bool = True
    #: ADR-0048: after the sizing, gather what the bundle does not know about the files the change
    #: will touch — author concepts, ask the product role, and ask the requester ON THE CARD for
    #: what neither could establish — BEFORE the plan spends a budget. OPT-IN, and it runs only
    #: under `okf_gate: enforce`: every project is dark before its first backfill, and a gather
    #: that fired on every card of every un-onboarded project would bounce them all (refutation 6).
    #: `false` by default because a default that changes behaviour for a manifest that does not
    #: mention it is a schema bump (the compatibility rule below), and this one is not worth one.
    gather: bool = False
    #: Criteria that ask for something no pass can produce (a live lane, a manual run, a result
    #: recorded in the PR/card, a person's check) are stopped before the card is sized or split,
    #: with a sentence saying to write a test CI runs. `off` skips that check and nothing else.
    unmeetable_criteria: Literal["on", "off"] = "on"

    @field_validator("unmeetable_criteria", mode="before")
    @classmethod
    def _unmeetable_criteria_in_yaml_spelling(cls, value):
        # YAML 1.1 reads bare `on`/`off` as booleans; both spellings mean what they say.
        if isinstance(value, bool):
            return "on" if value else "off"
        return value.strip().lower() if isinstance(value, str) else value


class PreviewConfig(BaseModel):
    """How to assemble the PRODUCT for one change, so a person can use it before the merge
    (ADR-0050 D3–D4; the design on #265).

    THE CLIENT'S COMPOSE FILE IS THE SHAPE, and this block only says what that file does not know.
    `compose` names one file or several, merged the way the compose CLI merges them, READ FROM THE
    BASE BRANCH — the agent edits this repository, so the change's own compose file never runs.
    `expose` is what a person may open; `data` how each service's data is migrated and seeded
    (always into fresh volumes — never a copy of production); `exclude` the services a preview
    does not run. Which service is "from the change" is not declared here: it is derived from
    what each service is built and mounted from, against the change's own diff. `entry` is the
    exposed service a person LANDS on (#435) — declared when the structure cannot say it;
    undeclared, a service the compose file builds from the repository is the landing page and a
    service that only names an image never is.

    Declare nothing, and nothing changes."""

    model_config = _STRICT

    #: One file or several, relative to the repository root. NO default: a preview of a file
    #: nobody named would be a guess.
    compose: list[str] = Field(min_length=1)
    #: service → the port it listens on INSIDE its container. Each gets a host of its own.
    expose: dict[str, int] = Field(min_length=1)
    #: service → a shell command, or an argument list for an image with no shell.
    data: dict[str, str | list[str]] = Field(default_factory=dict)
    #: compose services a preview does not run.
    exclude: list[str] = Field(default_factory=list)
    #: the exposed service a person lands on (#435); "" = derived (see the docstring)
    entry: str = ""

    @field_validator("compose", mode="before")
    @classmethod
    def _one_file_is_a_list_of_one(cls, v):
        return [v] if isinstance(v, str) else v

    @field_validator("compose")
    @classmethod
    def _relative_and_inside(cls, v: list[str]) -> list[str]:
        for path in v:
            p = (path or "").strip()
            if not p or p.startswith(("/", "~")) or "$" in p or ".." in p.split("/"):
                raise ValueError(f"preview.compose {path!r} must be a path inside the repository "
                                 "(relative, no `..`, no `~`, no `$`)")
        return v

    @model_validator(mode="after")
    def _consistent(self) -> PreviewConfig:
        bad = {k: v for k, v in self.expose.items() if not 1 <= int(v) <= 65535}
        if bad:
            raise ValueError(f"preview.expose ports must be 1–65535, got {bad}")
        both = sorted(set(self.expose) & set(self.exclude))
        if both:
            raise ValueError(f"preview.expose and preview.exclude both name {both}")
        excluded_data = sorted(set(self.data) & set(self.exclude))
        if excluded_data:
            raise ValueError(f"preview.data names excluded services {excluded_data}")
        if self.entry and self.entry not in self.expose:
            raise ValueError(f"preview.entry names {self.entry!r}, which preview.expose does not "
                             f"list — a person can only land on a service they may open")
        return self


#: The manifest schema versions THIS build understands.
#:
#: `.beeverforge/project.yaml` is the platform's most-used public API: the one file every client
#: writes,
#: living in the client's own repository, outside our release cycle. On publication its shape
#: becomes a compatibility commitment whether or not anybody decided to make one.
#:
#: THE COMPATIBILITY RULE, so a future change knows which side of the line it is on:
#:
#:   stays version 1   adding an OPTIONAL field · widening what a field accepts · a new component
#:                     key · a default that changes nothing a manifest already relies on
#:   needs a bump      removing or renaming a field · narrowing what one accepts · changing what
#:                     an existing field MEANS · a default whose new value changes behaviour for
#:                     a manifest that does not mention it
#:   may refuse in a   a shape that silently did the WRONG THING — keeping version 1, with the
#:   pre-1.0 minor     reason AND the fix named in the refusal, and an upgrade note in that
#:                     release's notes (#501, #518)
#:
#: THE THIRD LINE IS NARROWING WITHOUT A BUMP, and it is written down because #501 already did it:
#: a stage nothing observes, and environments the derived chain never walks, loaded and announced
#: a delivery about something nobody had seen. A bump would have told every such client "your
#: manifest is from the future" when the truth is "your manifest was always lying to you". Before
#: 1.0 that is a minor release's to refuse — never a patch's, never silently, and never a shape
#: that was merely unusual: only one whose result was wrong.
#:
#: `extra="forbid"` already catches a field we do not know. It cannot catch a field whose meaning
#: changed under a name we do — which is why the version exists and why an unknown one must raise
#: rather than be tolerated. Same rule as ADR-0022 for provider kinds: a wrong version does not
#: fail like a missing one, so the error names what IS supported and is actionable at load time.
SUPPORTED_MANIFEST_VERSIONS: frozenset[int] = frozenset({1})


class Gate(BaseModel):
    """One validation command and the policy around it.

    `validate:` values were bare strings, so every gate BLOCKED and every failure fed the repair
    loop. That is right for `test` and wrong for the thing C-37 exists to allow: a security or
    licence scan on a real codebase starts noisy, and a scanner wired as a blocking gate on day
    one is the first thing a client turns off — after the platform has spent agent money trying to
    "fix" a CVE in a transitive dependency it cannot fix.

    ADVISORY runs it, reports it, and stops there: it never fails the job, never blocks the merge,
    never triggers repair. The evidence still lands where a human reads it, which is the whole
    point — an advisory result nobody sees is a log, not a gate.

    Backward compatible by construction: a plain string is still a blocking gate with the default
    timeout, so no existing manifest changes meaning.
    """

    command: str
    #: report, never block, never repair. Default False — a gate that silently stopped blocking
    #: would be the worse direction of this change.
    advisory: bool = False
    #: A scan measured in minutes must not borrow the test suite's wall. None → the default.
    timeout_minutes: int | None = None


class Timeouts(BaseModel):
    """How long each step of a run is waited for, in minutes, where a project needs other than the
    defaults: a restore of a large solution, a suite of an hour, a deploy that is always slow. The
    stop of a step that reached its time names the key that gives it more (`named`)."""

    model_config = ConfigDict(extra="forbid")

    #: each command of `setup:`
    setup_minutes: int = Field(30, ge=1, le=120)
    #: a gate of `validate:` that declares no `timeout_minutes` of its own. When every red gate only
    #: reached its time, the card stops with no repair pass
    gate_minutes: int = Field(30, ge=1, le=120)
    #: the command that lists the project's tests
    inventory_minutes: int = Field(5, ge=1, le=60)
    #: the run of `e2e_workflow` a card asks for
    e2e_minutes: int = Field(25, ge=1, le=120)
    #: the deploys still running along the promotion chain, all its stages together: past the first
    #: look the engine waits and looks again, so no box stands for them
    promotion_minutes: int = Field(120, ge=1, le=1440)

    def named(self, key: str) -> str:
        """The words a stop says its limit with: how long it was, and the key that sets it."""
        return (f"{getattr(self, key)} minutes (`timeouts.{key}` in `.beeverforge/project.yaml` "
                f"gives it more)")


#: The validation-context key that carries what the MANIFEST CANNOT KNOW about its own project:
#: that the CI watching it reads no deploy at all, and that CI's kind (#518). Which CI watches a
#: project is the REGISTRY's (`forge.options.ci`, or the forge's kind — `local` maps to `none`),
#: not the client's file, so `loader.load_manifest` fills it from the project's row and every
#: other `Manifest(...)` — a test, a proposal being drafted — validates without it.
CI_THAT_READS_NO_DEPLOY = "ci_that_reads_no_deploy"


#: Where a required check's findings live, as the manifest may declare it: a PR comment.
FINDINGS_PLACES = ("comment",)


class CheckDecl(BaseModel):
    """WHERE A REQUIRED CHECK'S FINDINGS LIVE — the project says so, the core names no workflow.

    A check that reviews the pull request and requests changes publishes a status (red) and puts
    its report elsewhere. `findings: comment` says the report is a PR comment whose body starts
    with `marker` and that `author` wrote; the merge watch then repairs from it like a red build
    instead of parking.

    `author` IS REQUIRED, because the findings become an agent's work order and anybody who can
    open the pull request can comment on it: a stranger's comment that copies the marker and the
    head commit would otherwise say what the factory changes (#1205's review)."""

    model_config = _STRICT

    findings: str
    marker: str = ""
    #: The login whose comment counts, as the forge names it (how a forge spells a bot's login is
    #: the forge row's to read: `adapters/forge/github.py::_same_login`).
    author: str = ""
    #: THE WORDS A VERDICT WITH NO FINDINGS IS PUBLISHED AS, in the status's own description, or
    #: the title of a check run, which has none
    #: ("Inconclusive", "Review unavailable"): the review ended without saying what to change, so
    #: the merge watch re-runs it once instead of sending an agent after findings that do not
    #: exist. Empty: every verdict that is not a pass is read for its findings (#1205).
    inconclusive: list[str] = Field(default_factory=list)
    #: THE WORKFLOW FILE THAT RUNS THE CHECK AGAIN, dispatched with `rerun_input` set to the pull
    #: request's number (`gh workflow run <file> -f <input>=<n>`). A file name, never a path or an
    #: option: it ends up in an argument list. Empty: the forge's own re-run of failed jobs.
    rerun_workflow: str = ""
    rerun_input: str = "pr"

    @field_validator("rerun_workflow", "rerun_input")
    @classmethod
    def _a_name_not_a_path_or_an_option(cls, v: str, info: ValidationInfo) -> str:
        if v and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", v):
            raise ValueError(
                f"`checks.<name>.{info.field_name}` is {v!r}: a workflow file name or an input "
                f"name is letters, digits, `_`, `.` and `-`, and does not start with `-`.")
        return v

    @field_validator("findings", mode="before")
    @classmethod
    def _findings_is_known(cls, v: object) -> object:
        if v not in FINDINGS_PLACES:
            accepted = ", ".join(f"`{p}`" for p in FINDINGS_PLACES)
            raise ValueError(
                f"`checks.<name>.findings` is {v!r}, which this build does not know — "
                f"accepted: {accepted}.")
        return v

    @model_validator(mode="after")
    def _a_comment_has_a_marker(self) -> CheckDecl:
        if self.findings == "comment" and not self.marker.strip():
            raise ValueError(
                "`checks.<name>.findings: comment` needs a `marker` — the text the comment's "
                "body starts with — or any comment would be taken for the check's findings.")
        if self.findings == "comment" and not self.author.strip():
            raise ValueError(
                "`checks.<name>.author` is missing — the login that publishes the check's comment "
                "— or anybody who can comment on the pull request could write the findings an "
                "agent acts on.")
        return self


class ForgeOnlyStep(BaseModel):
    """A step of the project's pull-request pipeline that the box cannot run, and why.

    THE REASONS ARE A CLOSED LIST because "we do not run it" is not one: each names something a box
    has not got, so a step that fits none of them is a check the box can run — a dependency audit, a
    secret scan — and belongs under `validate:`."""

    model_config = _STRICT

    #: The step as the pipeline names it (`displayName`, `name`), or its command when it has none.
    step: str = Field(min_length=1)
    reason: Literal[
        "needs-a-secret",       # a service connection, a key vault, an authenticated feed
        "needs-containers",     # it builds, starts or serves a container image
        "deploys",              # it changes something that runs
        "reports",              # it publishes or records a result and decides nothing
        "reads-the-pull-request",  # it is about the pull request, not the code
    ]


class Manifest(BaseModel):
    model_config = _STRICT_BY_NAME

    #: Schema version. Absent means 1 — every manifest in the field today omits it, and refusing
    #: those would break every existing client to gain a guarantee about the future.
    version: int = 1

    @field_validator("version")
    @classmethod
    def _version_is_supported(cls, v: int) -> int:
        if v not in SUPPORTED_MANIFEST_VERSIONS:
            known = ", ".join(str(n) for n in sorted(SUPPORTED_MANIFEST_VERSIONS))
            raise ValueError(
                f"manifest version {v} is not supported by this build — known: {known}. "
                "A manifest written for a newer platform may mean something different by a field "
                "this build already understands, so it is refused rather than guessed at."
            )
        return v

    @field_validator("derived_files")
    @classmethod
    def _a_derived_file_is_named_and_has_its_command(cls, v: dict[str, str]) -> dict[str, str]:
        for pattern, command in v.items():
            if not pattern.strip(" */?."):
                raise ValueError(
                    f"`derived_files` names {pattern!r}, which is every file: a conflict in one "
                    "written by hand would be settled by dropping the change. Name the files the "
                    "command writes.")
            if not command.strip():
                raise ValueError(f"`derived_files.{pattern}` needs the command that writes it")
        return v

    setup: list[str] = Field(default_factory=list)  # how to install deps
    # WHAT `setup:` STARTS FROM (`orchestrator/clean_environment.py`). `image`, the default: the
    # Python the box image carries, packages included, as always. `clean`: a Python environment that
    # holds no package, entered by every command of the box, so an unpinned requirement installs the
    # version the project's own pipeline installs.
    setup_environment: Literal["image", "clean"] = "image"
    base_branch: str = "main"

    # Repo-wide validation (e.g. a repo-wide `make test` run across the whole repo).
    # Per-component validation adds to this; the framework runs the union applicable
    # to the touched components. YAML key `validate:`; attribute `validation` to
    # avoid shadowing BaseModel.validate.
    validation: dict[str, str | Gate] = Field(default_factory=dict, alias="validate")

    # THE STEPS OF THE PROJECT'S OWN REQUIRED BUILD THAT THE BOX CANNOT RUN, each with its reason
    # (`onboarding/forge_steps.py`). `box prove` names every other step no gate runs. Absent, a
    # project is told, and nothing of it changes.
    forge_only: list[ForgeOnlyStep] = Field(default_factory=list)

    @field_validator("validation")
    @classmethod
    def _no_deployment_role(cls, value: dict[str, object]) -> dict[str, object]:
        return _refuse_deployment_roles(value)

    docs: DocRoles = Field(default_factory=DocRoles)
    components: dict[str, Component] = Field(default_factory=dict)

    # WHAT THIS PROJECT IS — the class, resolved as a cascade layer (`policy/profiles.py`).
    #
    # A PLAIN STRING AND DELIBERATELY NOT AN ENUM. `poc | legacy | greenfield | mobile` is wrong at
    # the first client with a nature nobody anticipated, which is the same reason the concept
    # taxonomy is open: every company will have its own. The core ships worked examples; a client
    # writes theirs in `.beeverforge/profiles/` and that layer wins.
    #
    # ABSENT IS ORDINARY. Most projects need no profile and `None` means exactly that — it is not
    # the same fact as naming a profile that does not resolve, which is a hold (`ProfileError`),
    # because a project that believes it runs under rules the platform never applied is the one
    # failure this must not degrade into silence.
    profile: str | None = None

    # PATHS THIS PROJECT ADDS to the deployment's protected list (`policy/protected.py`). The
    # verifier's own inputs — a change touching one of these is human-gated by definition, because
    # the thing being measured cannot also move the ruler.
    #
    # ADDITIVE ONLY, and there is no field for removal. A project inherits the deployment floor and
    # may tighten it; `floor.yaml` states the reason about its own gates and it holds here word for
    # word — an off switch for the floor is the first thing that gets set.
    protected_paths: list[str] = Field(default_factory=list)

    # THE FILES A COMMAND WRITES, and the command that writes each (#1303): a generated API
    # description, a lock file, a snapshot. Keyed by path or glob, read as a component's `path` is.
    # A conflict with the base that is only in these is settled by running their commands on the
    # base and the card together, in the box the gates run in, with no model
    # (`orchestrator/derived_files.py`). Absent → such a conflict gets a builder pass, as any other.
    derived_files: dict[str, str] = Field(default_factory=dict)

    # WHERE A REQUIRED CHECK'S FINDINGS LIVE, by the check's name (`CheckDecl`). Absent → no check
    # is read for findings, and every decision on the checks is what it was.
    checks: dict[str, CheckDecl] = Field(default_factory=dict)

    # HOW TO ASSEMBLE THE PRODUCT FOR A PREVIEW BEFORE THE MERGE (ADR-0050; `PreviewConfig`).
    # Absent → no preview of this project, and nothing else changes.
    preview: PreviewConfig | None = None

    # THE FIRST COMMAND WHOSE STDOUT THIS PLATFORM READS. Enumerate this project's tests and the
    # census compares the count before and after the change: a suite that exits 0 because forty
    # tests stopped being COLLECTED exits 0 just as convincingly as one that exits 0 because forty
    # tests passed, and only the exit code was ever read.
    #
    # ONE IDENTIFIER PER LINE AND NOTHING ELSE, AND THAT IS A CONTRACT RATHER THAN A STYLE NOTE.
    # The platform cannot tell a test id from a header, a warning or a timing line in a language it
    # has never heard of — `census.inventory_of` drops what it can prove is not an identifier and
    # keeps the rest verbatim, because guessing at id shapes is the same mistake as guessing the
    # command. So anything else the command prints IS COUNTED AS A TEST, and if that output moves
    # between the two runs the census moves with it. It can move UP while the suite shrank, which
    # opens the gate this exists to close.
    #
    # THIS IS MEASURED, NOT FEARED, and the platform's own first example was the counter-example:
    # `pytest --collect-only -q` on this repository counted 8529 where pytest reported 8524, the
    # difference being the warnings block `-q` does not suppress. So the QUIET form of each command:
    #
    #     pytest --collect-only -q -p no:warnings --no-header
    #     go test -list . ./... | grep -E '^(Test|Example|Benchmark|Fuzz)'   # drops `ok pkg 0.0s`
    #
    # `_take_census` logs the number it read on every run, so an adopter can compare it against
    # what their own runner reports on day one rather than after a silent miss.
    #
    # THE PROJECT'S TO DECLARE, for the reason `floor.yaml` gives about `test:`: there is no
    # command that enumerates a project's tests in every language and layout, and a guessed one
    # either fails everywhere or succeeds having enumerated nothing — a census of the empty set.
    # Absent means no census runs, which is ordinary; it does not mean no tests vanished.
    test_inventory: str | None = None

    # Knowledge Layer (ADR-0017 · ADR-0035 · docs/knowledge-layer.md). On every merge that changes
    # sources the platform regenerates the deterministic module map and publishes it into the
    # project's CONTEXT repository, at `.okf/repos/<owner>--<name>/` (never into THIS project's
    # own repo — D-6 UPDATE); each job then injects it so the agent LOCATES code faster and
    # verifies against the real files (§7 — the code stays ground truth, the map only says where
    # to look).
    #
    # ON BY DEFAULT since 2026-08-02 (ADR-0035). It shipped opt-in with an A/B behind it, on
    # the rule that the layer does not advance until cost per ticket drops. It dropped. The product
    # owner: *"this has already proven very efficient… we had left it in A/B mode, but now it is
    # for real."*
    #
    # Turning it on cannot make a run worse than leaving it off, and that is a property rather than
    # a hope: the bundle is injected ONLY when its checksums prove it describes that job's own
    # checkout, and a missing, stale or orphaned bundle degrades to injecting nothing (§12) rather
    # than to an error. That freshness gate is what makes a default safe.
    #
    # `false` remains available for a project that wants it off. By hand:
    # `beeverforge knowledge build|check <project>`.
    knowledge_map: bool = True

    # HOW MANY CONCEPTS ONE BACKFILL PASS MAY AUTHOR — the dial that keeps a semantic pass
    # quotable. The module map above is deterministic and free; a CONCEPT costs a model call, so
    # its cost has to be bounded by something. Bounding it by the repository's size is what
    # `propose_context` refuses in as many words ("an onboarding step whose cost depends on the
    # size of the client's monolith is one nobody can quote a price for"), so it is bounded by a
    # NUMBER THE PROJECT DECLARES instead: ten modules and ten thousand cost the same N.
    #
    # THE DEFAULT IS DELIBERATELY SMALL. The first pass on a legacy repository is the one nobody
    # budgeted for, and a default that spends twenty calls on a stranger's monolith is a default
    # that gets the whole feature switched off. A project that wants deeper coverage raises this;
    # `0` turns concept authoring off entirely and leaves the deterministic map untouched.
    #
    # WHAT THE NUMBER CANNOT BUY IS COVERAGE, and the bundle says so rather than implying
    # otherwise: N concepts on a 900-module repository describe N modules, and the manifest's
    # coverage table carries both numbers so a reader sees the denominator.
    #
    # AND IT IS PER REPOSITORY, NOT PER PRODUCT. A product that declares several `sources` is
    # backfilled one repository at a time (#76), and each repository's OWN manifest — this file,
    # in that repository — bounds the concepts authored for it. The number here is what THIS
    # repository may spend; a product of four repositories spends up to four such numbers, one
    # each, and the outcome's per-source sentences say what each one cost. Said here because
    # the meaning changed the day the backfill learned to read every source, and a budget whose
    # meaning changed in silence is the shape #62 exists to prevent (review of #76).
    okf_concept_budget: int = Field(default=5, ge=0, le=50)

    # ADR-0046 — what the knowledge gate DOES with its stance on a change. `advise` (the default)
    # writes the per-file verdicts into the pull request and moves nothing; `enforce` sends an
    # amber change to a person and parks a dark one with the question asked; `off` does not run
    # it. The default is advise for the reason the concept budget's default is small: every
    # project is dark before its first backfill, and a default that refused every change on day
    # one is a default that gets the gate switched off exactly where it is most needed.
    okf_gate: Literal["off", "advise", "enforce"] = "advise"

    # ADR-0019 — this repo's documentation/requirements repository, `owner/name`. A CLAIM, not an
    # authorization: the deployment's registry decides which docs repo a project may use, and a
    # claim that disagrees turns the product module OFF rather than redirecting it (anyone with
    # write access here could otherwise point it at any repository at all).
    #
    # Declared here anyway, because it answers a question the registry cannot: someone who clones
    # this repo can find its requirements without access to the factory's configuration. And since
    # both sides declare it independently, a disagreement becomes DETECTABLE instead of silent.
    docs_repo: str | None = None

    # Optional project-level tightening of permissions (never loosening — D-2). NOT IMPLEMENTED:
    # accepted and read by nothing (`loader.py::_INERT` lists it; docs/STATUS.md, "Known gaps").
    permissions: dict[str, object] = Field(default_factory=dict)

    # Scope-explosion threshold (ADR-0001 D-6): abort to refinement past this. Enforced in
    # `orchestrator.validation.scope_explosion`, checked against the diff right after execution —
    # before suppression-repair or review spend anything on a ticket that already needs a human's
    # judgment about SCOPE, not a fix. `None` (either field) means this project has not opted in.
    max_touched_components: int | None = None
    max_diff_lines: int | None = None

    # DEPRECATED (ADR-0013, owner decision): file/step COUNT is no longer a sizing criterion.
    # Sizing is INVEST-only (one cohesive, independent, testable outcome) — a rename or a
    # legitimately full-stack feature may touch many files and still be ONE ticket. Kept only so
    # existing project.yaml files that set them still load; nothing reads them now. Remove later.
    max_plan_files: int | None = None
    max_plan_steps: int | None = None

    # Economic ceiling per ticket (ADR-0002): the true runaway guard, independent of turn
    # mechanics. Cumulative agent spend (plan + execute + repair) past this holds the job
    # for a human. None = no ceiling.
    max_cost_usd: float | None = None

    # ADR-0014: single-agent execution. With a frontier model the plan→execute SPLIT costs a
    # handoff — the planner reads the repo, understands it, serialises a text plan (lossy), and a
    # SECOND cold agent re-reads the same files and re-derives the context. A capable model plans
    # AS it codes, in one warm context. Default False = single agent (investigate+plan+implement
    # in one pass). True = the dedicated read-only planner runs first (KEEP AGNOSTIC: a client on
    # a weaker model that flails without an explicit plan sets this True). Also requires the
    # adapter to expose plan(); an adapter without it is single-agent regardless.
    planner_stage: bool = False

    # ADR-0014: review posture. "advisory" (default) — the review still runs and its findings are
    # POSTED to the PR as a comment. Findings that are not criteria NEVER trigger the repair loop,
    # NEVER request changes, and NEVER block auto-merge. A criterion the review reads as not met
    # does earn one builder pass with its finding (#1300), because the acceptance gate holds the
    # merge for it anyway. The real quality floor is deterministic (tests · lint · type · security
    # · CI) plus the executor's own TDD; an LLM reviewing LLM output is a fuzzy, expensive layer,
    # so it informs a human instead of gating autonomously. "blocking" — the old behaviour (bounded
    # review-repair + request-changes + gates auto-merge), for teams that want it or a weaker
    # model. "off" — skip the review entirely.
    review_mode: Literal["advisory", "blocking", "off"] = "advisory"

    # Bounded review-repair (ADR-0006): a criterion the review reads as not met earns this many
    # builder passes (+ an independent re-review) in either review mode; under
    # review_mode="blocking", a REJECTED review with actionable findings also gets them. The
    # findings go back to the executor before handing the PR to a human or the Tech Lead's pass.
    # Default 1 — the review is subjective, so more rounds risk executor<->reviewer ping-pong.
    # 0 disables.
    review_repair_max_attempts: int = Field(1, ge=0, le=10)

    # Suppression-repair (ADR-0011): when a diff ADDS a gate-suppression (# pragma: no cover /
    # noqa / type: ignore / nosec), the executor gets this many autonomous passes to RESOLVE it
    # in the sandbox — remove the ones it can make properly testable, keep+justify the genuinely
    # untestable wiring — before it ever reaches a human. Default 1; 0 disables (straight to the
    # old human-review behaviour). A coverage pragma that survives is then vetted by the reviewer.
    suppression_repair_max_attempts: int = Field(1, ge=0, le=10)

    #: THE AREAS OF THE REPOSITORY (#1162): an area name and the path globs it holds. Empty — the
    #: default — means each top-level directory is an area and a root file belongs to `root`.
    #: A map that is malformed is NOT a load error: it is read as empty, so every card keeps
    #: running as before, and `areas_problem` is the one sentence naming the bad entry.
    areas: dict[str, list[str]] = Field(default_factory=dict)
    areas_problem: str = ""

    @model_validator(mode="before")
    @classmethod
    def _a_malformed_area_map_is_refused_and_the_cards_run_without_areas(cls, data):
        if not isinstance(data, dict):
            return data
        # `areas_problem` IS THE LOADER'S WORDS, never a manifest's: cleared whether or not the
        # manifest has an `areas:` key
        data = {k: v for k, v in data.items() if k != "areas_problem"}
        if "areas" not in data:
            return data
        from beeverforge.areas import read_map

        read, problem = read_map(data.get("areas"))
        if problem:
            logging.getLogger("beeverforge.manifest").warning("BEEVERFORGE_AREAS_REFUSED %s",
                                                              problem)
        return {**data, "areas": read, **({"areas_problem": problem} if problem else {})}

    #: SERIAL PATHS (#1323): path globs (`migrations/**`) where two cards never run together — a
    #: migration chain, a composition root. Empty (the default) is the hold of #1163 as it was. A
    #: list that is malformed is NOT a load error and NOT empty: it is read as no paths and
    #: `serial_paths_refused` is `[cause, entry]` naming the bad glob (`areas.SERIAL_REFUSED`),
    #: which the scan reads as a list it cannot trust (no card starts beside another) and says in
    #: the project's language; `serial_paths_problem` is the same in the loader's one sentence.
    serial_paths: list[str] = Field(default_factory=list)
    serial_paths_refused: list[str] = Field(default_factory=list)

    @property
    def serial_paths_problem(self) -> str:
        """The refused list in one English sentence, as the loader logs it; "" when it is fine."""
        from beeverforge.areas import serial_problem

        return serial_problem(self.serial_paths_refused)

    @model_validator(mode="before")
    @classmethod
    def _a_malformed_serial_list_is_refused_and_no_card_starts_beside_another(cls, data):
        if not isinstance(data, dict):
            return data
        # `serial_paths_refused` IS THE LOADER'S WORDS, never a manifest's (nor the sentence's
        # name, which is no field)
        data = {k: v for k, v in data.items()
                if k not in ("serial_paths_refused", "serial_paths_problem")}
        if "serial_paths" not in data:
            return data
        from beeverforge.areas import read_serial_paths, serial_problem

        read, refused = read_serial_paths(data.get("serial_paths"))
        if refused:
            logging.getLogger("beeverforge.manifest").warning("BEEVERFORGE_SERIAL_PATHS_REFUSED %s",
                                                              serial_problem(refused))
        return {**data, "serial_paths": read,
                **({"serial_paths_refused": refused} if refused else {})}

    # ADR-0013: pre-Fargate sizing gate + effort governance + autonomous recovery.
    preflight: PreflightConfig = Field(default_factory=PreflightConfig)
    # The ticket-wide effort budget (cumulative agent turns across executor + repairs +
    # recoveries + resumes). THIS is the size/effort governor — the per-invocation turn cap is
    # only an anti-runaway backstop. On a subscription, turns are the honest effort currency.
    effort_budget_turns: int = Field(400, ge=50, le=5000)
    # Autonomous stuck-recovery ladder (D5): continue-session, then a fresh recovery pass.
    # 0 disables (a stop goes straight to a resumable hold).
    recovery_max_attempts: int = Field(2, ge=0, le=5)
    # After an autonomous split (D3), send the children straight to TO-DO in order (True, the
    # lights-out flow — each part waits, by `depends_on`, until the part before it is delivered)
    # or leave them in Backlog for a human to sequence (False).
    split_to_todo: bool = True

    # On-demand e2e (ADR-0008): a ticket carrying `e2e_label` is NOT implemented — the platform
    # just DISPATCHES `e2e_workflow` (a workflow_dispatch GitHub Actions workflow), watches it,
    # and reports pass/fail on the ticket. Lets e2e leave the every-PR CI (heavy) and run
    # deliberately via a labelled ticket. None workflow → the e2e-ticket path is off.
    e2e_label: str = "e2e"
    e2e_workflow: str | None = None  # e.g. "e2e.yml"

    #: THE NAME OF THE DATE FIELD `card_forecast` WRITES ON THE PROJECT'S BOARD (#511): a GitHub
    #: Projects date field, named by the project, never created by the platform. Absent (the
    #: default) turns the action off — it writes nothing and says why.
    forecast_field: str | None = None

    # PR merge posture (ADR-0001 D-12). Default is human-on-PR: the bot opens the PR,
    # posts the review, requests reviewers, and stops. `auto` lets the bot merge when
    # the review is not rejected, all validations pass, and no touched component is
    # high risk.
    merge_policy: Literal["human", "auto"] = "human"
    # THE REQUIRED CHECK THAT VERIFIES A CHANGE (#1200), by the name the forge reports it under
    # (e.g. `opus/semantic-review`): an independent review that reads the pull request, the issue,
    # the project's rules and the tests. Under `merge_policy: auto`, its pass on the pull request's
    # HEAD commit settles a change this platform's own review marked NOT VERIFIED, when the forge
    # calls the pull request clean, and the merge is pinned to that commit. None (the default):
    # NOT VERIFIED goes to a person. It settles nothing else — a rejected blocking review, a hard
    # suppression, a protected path and a high-risk component still go to a person.
    merge_verified_by: str | None = Field(default=None, min_length=1, max_length=200)
    # WHOSE REVIEW THREADS THE FACTORY RESOLVES once a pass it ran has answered them (#1273):
    # `bots` (on) or `people` (off; and then only a thread the pass fixed). A thread still open is
    # never resolved.
    resolve_review_threads: ResolveReviewThreads = Field(default_factory=ResolveReviewThreads)
    reviewers: list[str] = Field(default_factory=list)  # requested on the human path

    # Bounded repair loop (ADR-0001 D-12): on failed validation the agent gets up to
    # this many fix attempts before the job fails. 0 disables repair. Five since #1124: a repair
    # is checked on the tests it can have changed, not on the whole suite. The cost ceiling and
    # the effort budget end the loop earlier. Gates that only reached their time get none.
    repair_max_attempts: int = Field(5, ge=0, le=10)

    #: How long each step of a run is waited for on this project (`Timeouts`).
    timeouts: Timeouts = Field(default_factory=Timeouts)

    # Post-merge deploy WATCH (ADR-0005). When the project deploys itself via its own CI
    # (e.g. a GitHub Actions `deploy` workflow on push to main), the platform OBSERVES that
    # deploy and NOTIFIES its outcome — it never blocks: the merge already frees the floor for
    # the next ticket, and the watch runs async (an abandoned child workflow). None = off.
    post_merge_deploy: PostMergeDeploy | None = None

    # Promotion to environments (ADR-0001 D-12). The framework triggers merge/tag and
    # observes; the pipeline executes. Prod is human-gated by default.
    environments: dict[str, Environment] = Field(default_factory=dict)
    #: The promotion chain, DECLARED BY THE CLIENT, in order — `promote: [dev, qa, prod]` (#109).
    #: The LAST entry is production: the human gate sits before it, always, whatever it is called
    #: — which is what lets a regulated client's manifest agree with their change-management
    #: document instead of renaming their homologação to `staging` to satisfy ours. Empty (the
    #: default) derives the chain from the two fixed names, exactly as the tail always behaved:
    #: `staging` observed if declared, `prod` gated if declared — the default is the product.
    #: Environments with no `promote:` and neither name are refused: that chain walks nothing,
    #: and the delivery would be announced at the merge (#501).
    promote: list[str] = Field(default_factory=list)
    prod_tag_prefix: str = "v"  # tag = <prefix><version>; triggers the prod pipeline
    # Prod is human-authorized, always — only these logins may approve a release
    # (they also authenticate with a password; see beeverforge/approvals.py). No auto-to-prod.
    prod_approvers: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _the_chain_names_only_declared_environments(self) -> Manifest:
        """A `promote:` step with no `environments:` entry is a mistake, not configuration.

        REFUSED, unlike the inert-environment WARNING one door over, and the asymmetry is earned:
        an extra environment nobody watches degrades observability; a chain step that names
        nothing would have the tail 'verify' a stage with no deploy ref and no health URL — a
        vacuous green in the exact place a regulated client put the stage BECAUSE it must be
        checked. Duplicates are refused for the same reason a board refuses two same-named
        columns: the order IS the meaning."""
        undeclared = [n for n in self.promote if n not in self.environments]
        if undeclared:
            raise ValueError(
                f"promote: names {undeclared}, but environments: declares no such entry — every "
                f"step of the chain needs the environment it promotes into (declared: "
                f"{sorted(self.environments) or 'none'})")
        dupes = sorted({n for n in self.promote if self.promote.count(n) > 1})
        if dupes:
            raise ValueError(
                f"promote: lists {dupes} more than once — the chain is an order, and a stage "
                f"cannot come both before and after itself")
        return self

    @model_validator(mode="after")
    def _the_derived_chain_walks_something_declared(self) -> Manifest:
        """Environments with no `promote:` must name at least one stage the DERIVED chain walks.

        WITHOUT `promote:` THE CHAIN IS DERIVED FROM TWO FIXED NAMES — `staging` observed, `prod`
        gated — so a manifest whose only environment is `qa` (or `homologacao`, or `dev`) handed
        the tail an empty chain: the promotion ended DONE the instant after the merge and the
        delivery was announced then, about a stage nothing had looked at (#501). The client
        declared an environment precisely so it would be watched, and it was the one thing that
        never was.

        REFUSED, NOT WARNED, and the line between the two is the one `loader._say_what_is_inert`
        already draws: a SPARE environment beside a chain that walks something is a degraded
        watch, and the work is still observed up to a stage; here the whole chain is empty, and
        what comes out of it is an announcement. The remedy is in the message, because there are
        exactly two and both are one line."""
        if self.environments:
            stages, production = self.promotion_chain()  # a declared chain always has production
            if not stages and production is None:
                raise ValueError(
                    f"environments: declares {sorted(self.environments)} and there is no "
                    f"promote:, so the chain is derived from the two fixed names — `staging` "
                    f"observed, `prod` gated — and none of yours is either: nothing declared "
                    f"would be observed, and the delivery would be announced at the merge. "
                    f"Declare promote: naming your environments in order (the last one is "
                    f"production, approved by a person), or name them staging/prod")
        return self

    @model_validator(mode="after")
    def _every_stage_of_the_chain_is_observed(self) -> Manifest:
        """A stage the chain walks must declare something to observe: `deploy_ref`, `health_url`,
        or both.

        WITH NEITHER, `PromotionRunner._verify` HAS NOTHING TO READ AND ANSWERS "REACHED" — the
        stage counted as reached the moment the walk arrived at it, and the delivery was
        announced before anything had been seen (#501). That was documented as "passed through
        unchecked, and the ticket says so"; the ticket saying so does not make the announcement
        true, and a stage in the chain is there BECAUSE somebody wanted it checked.

        THE CONDITION IS `_verify`'s OWN — the same two fields, read the same way — so what is
        refused here is exactly what would have been waved through there, no more.

        ONLY THE CHAIN, production included: production is observed after its release the same
        way, and a production with nothing to probe is "live" the instant its tag is cut. An
        environment the chain does NOT walk is the other case and stays a WARNING
        (`loader._say_what_is_inert`): nothing is announced on its behalf, so it may be a spare,
        a sandbox, or a page somebody is sent to, and it loads."""
        stages, production = self.promotion_chain()
        walked = [*stages, *([production] if production else [])]
        blind = [name for name in walked
                 if (env := self.environments.get(name)) is not None
                 and not (env.deploy_ref or env.health_url)]
        if blind:
            raise ValueError(
                f"environments: {blind} {'is a stage' if len(blind) == 1 else 'are stages'} of "
                f"the promotion chain ({' → '.join(walked)}) with neither deploy_ref nor "
                f"health_url, so nothing would observe {'it' if len(blind) == 1 else 'them'}: the "
                f"stage would count as reached the moment it was walked, and the delivery would "
                f"be announced before anything was seen. Declare deploy_ref (the deployment "
                f"environment's own name at your provider), health_url (a page the platform "
                f"GETs), or both")
        return self

    @model_validator(mode="after")
    def _a_stage_no_ci_reads_is_probed(self, info: ValidationInfo) -> Manifest:
        """On a project whose CI reads no deploy (`ci: none`), every stage of the chain declares
        `health_url`.

        `deploy_ref` IS A QUESTION FOR THE CI, AND THIS ONE ANSWERS NOBODY. The `none` observer
        says `"none"` for every ref — true, and not an observation — so a stage watched only
        through its `deploy_ref` could never be seen: it counted as reached with nothing looked
        at, and the delivery waiting on it was announced (#518). `PromotionRunner._verify` now
        holds such a stage instead; refusing it HERE is what keeps that hold from being every
        delivery's fate on this project, and tells the operator before a card is spent on it.

        `health_url` IS THE CLIENT'S OWN PAGE, probed the same way whatever CI there is or is not,
        so it is the one observation left — and the fix the message names, beside the other one:
        a CI that reads deploys, which is the registry's to declare.

        THE MANIFEST CANNOT SEE ITS CI. Validated without the context — anywhere but
        `loader.load_manifest` — this says nothing, and #501's rule above still holds."""
        kind = (info.context or {}).get(CI_THAT_READS_NO_DEPLOY)
        if not kind:
            return self
        stages, production = self.promotion_chain()
        walked = [*stages, *([production] if production else [])]
        unprobed = [name for name in walked
                    if (env := self.environments.get(name)) is not None and not env.health_url]
        if unprobed:
            one = len(unprobed) == 1
            raise ValueError(
                f"environments: {unprobed} {'is a stage' if one else 'are stages'} of the "
                f"promotion chain ({' → '.join(walked)}) with no health_url, and this project's "
                f"CI is {kind!r}, which reads no deploy: deploy_ref is read by nobody, so nothing "
                f"could observe {'it' if one else 'them'} and the delivery would be announced "
                f"about a stage nobody saw. Declare health_url (a page the platform GETs) on "
                f"{'it' if one else 'each of them'}, or name a CI that reads deploys in the "
                f"project's registry row (`forge.options.ci`)")
        return self

    def promotion_chain(self) -> tuple[list[str], str | None]:
        """`(stages_to_observe_in_order, production_or_None)` — the one answer the tail walks.

        DECLARED chain: everything before the last is observed in order; the last IS production,
        by definition (#109 — *"portão humano antes do último"*). A client with environments but
        no production simply does not declare `promote:`.

        DERIVED (no `promote:`): the two fixed names, exactly the tail's historical shape —
        `staging` observed when declared, `prod` gated when declared, either alone still meaning
        what it always meant. A staging-only project finishes at merge with no gate to nowhere;
        a prod-only project gates immediately."""
        if self.promote:
            return list(self.promote[:-1]), self.promote[-1]
        stages = ["staging"] if "staging" in self.environments else []
        return stages, ("prod" if "prod" in self.environments else None)

    def where_a_person_looks(self, stage: str) -> str:
        """The address a HUMAN opens to check this stage, or "" when the project declared none.

        ONE RESOLVER, because the address has three possible homes and every reader that picked
        one for itself would disagree with the others (#122):

            environments[stage].url    the declaration, per stage — what a chain of `dev, qa,
                                       producao` needs, since each is a different place to look;
            post_merge_deploy.url      for the ONE stage that watch is about. It exists because
                                       most repositories record no deployment at all — they just
                                       deploy from a workflow — so the `environments:` route is
                                       offered exclusively to shops that need it least.

        `ProductConfig.staging_url` is the third and is NOT here on purpose: it lives on the
        deployment's registry rather than on the client's manifest, cannot express more than one
        stage, and is deprecated. The one caller that still reads it does so as a fallback, says
        so in its log, and only after asking this.

        NEVER `health_url`. A probe target is where a machine sends a GET and reads a status code;
        sending a person to `/api/v1/health` to confirm a feature is right is sending them to the
        wrong page. Both exist on the pilot's own staging deploy and they are different strings.
        """
        env = self.environments.get(stage)
        declared = str(getattr(env, "url", "") or "") if env else ""
        if declared:
            return declared
        watch = self.post_merge_deploy
        if watch and str(getattr(watch, "env", "") or "") == stage:
            return str(getattr(watch, "url", "") or "")
        return ""

    def stage_a_person_confirms(self) -> str:
        """Which stage somebody is asked to look at before the change goes further, or "".

        DECLARED WHEN IT MATTERS, DERIVED WHEN IT DOES NOT. `validate_with: product` on an
        environment says "a person confirms this one"; with nothing declared it is the LAST
        pre-production stage, which is what every shop means by "the test environment" and is the
        stage a production gate already implicitly asks about.

        THE POINT OF DERIVING IT is the case the card was opened for: a shop whose flow ENDS at
        staging declares no production, so the only validation loop that existed — the one behind
        the production gate — was unreachable for exactly the projects that most needed somebody
        to look. A stage nobody is gating still deserves an ask."""
        stages, production = self.promotion_chain()
        chosen = [name for name in stages
                  if str(getattr(self.environments.get(name), "validate_with", "") or "")
                  == "product"]
        if chosen:
            return chosen[-1]
        if stages:
            return stages[-1]
        # THE DERIVED CHAIN KNOWS TWO NAMES AND A COMPANY IS NOT OBLIGED TO USE THEM. With no
        # `promote:`, `promotion_chain` observes `staging` and gates `prod` — so a shop whose only
        # environment is called `qa`, or `homologacao`, yields no stages at all, and asking off the
        # chain alone would have left them exactly where this card found them: with a real test
        # environment and nobody ever sent to it. *"other companies may have another one, and I
        # have not seen anywhere this would work."*
        #
        # ONLY THE ASK IS WIDENED, never the observation: this decides who is invited to look, and
        # what the platform CHECKS is still `promotion_chain`'s answer. Production is excluded —
        # it has its own human gate and is nobody's staging.
        #
        # A `qa` ALONE NO LONGER REACHES HERE (#501): with nothing the derived chain walks, the
        # manifest is refused when it loads (`_the_derived_chain_walks_something_declared`). What
        # still does is `qa` beside a `prod` — a chain that gates production and observes no
        # stage before it, where `qa` is still the place a person is sent.
        declared = [name for name in self.environments if name != production]
        if declared:
            return declared[-1]
        watch = self.post_merge_deploy
        return str(getattr(watch, "env", "") or "") if watch else ""

    @model_validator(mode="after")
    def _inherit_the_deployment_floor(self) -> Manifest:
        """Merge the deployment's default gates into repo-wide `validate:` for every role this
        file leaves undeclared (`org_defaults/floor.yaml`).

        HERE, AND NOT IN THE LOADER, FOR ONE MEASURED REASON. The floor is inspected by
        `policy/conformance._effective_validation` and EXECUTED by
        `orchestrator/validation.applicable_validations` — and those two functions share exactly
        one input: this object's `validation` mapping. A default installed anywhere else satisfies
        one of them and not the other, which is the failure this platform has shipped ~21 times:
        conformance reporting a floor that is met while nothing runs, or a gate running that the
        floor cannot see. Merging into the model puts it in the one place both must read, along
        with `box_prove.gate_commands`/`_hash_commands`, so the proof covers the gate a job will
        actually run rather than a shorter list.

        REPO-WIDE IS THE POINT, not a shortcut. `applicable_validations` builds its map as preset
        (for touched components) → repo-wide → per-component overrides; a value merged into a
        component's stack preset would only run when a diff happened to reach that component,
        which is a coverage rule, not a floor. Repo-wide runs on every diff there is.

        THE PROJECT ALWAYS WINS. A role the file declares is left exactly as written — the merge
        only ever adds keys that are absent — so this can never change what an existing manifest
        means for a role it has an opinion about. That is also the entire override protocol: to
        replace a deployment default, declare that role.

        WHY `model_fields_set` IS PUT BACK. `declared_keys()` one method below exists to tell
        "the client wrote `validate:`" from "the client never wrote it", because **read, nothing
        there** and **never written** are different facts and `doctor`/`env check` report them
        differently. Assigning to a field marks it as set, so merging a default would make every
        manifest in the fleet claim it had declared `validate:` — the inherited gate would erase
        the very evidence that it was inherited. So the flag is restored to what the FILE said.
        """
        # A LATE IMPORT, not a style choice: `beeverforge.policy.__init__` imports `conformance`,
        # which
        # imports `beeverforge.contracts` — importing it at module scope here is a cycle that fails
        # at
        # interpreter start. The read behind it is cached for the process.
        from beeverforge.orchestrator.validation import (
            as_gate,  # lazy pkg; pure functions only (C-21)
        )
        from beeverforge.policy.presets import load_preset, org_default_validation

        defaults = org_default_validation()
        if not defaults:
            # None (unreadable) and {} (nothing declared) both mean nothing to merge. They are NOT
            # the same event, and they are told apart where it matters: `org_default_validation`
            # logs BEEVERFORGE_FLOOR_UNREADABLE for the first and `policy/conformance.check` reports
            # it as
            # an error against the INSTALL. Here the behaviour is identical and correct — inherit
            # nothing, and let `floor_reason` refuse a project with no `security` of its own,
            # exactly as it did before this file existed.
            return self
        inherited = {role: gate for role, gate in defaults.items() if role not in self.validation}
        if not inherited:
            return self

        # THE INVARIANT THIS BLOCK EXISTS TO KEEP, and it is the whole reason the loop below is not
        # one line: **inheriting a floor gate never REMOVES a command that would already have run.**
        #
        # Without it the merge is a silent downgrade. `applicable_validations` resolves preset →
        # repo-wide → per-component, so a role placed repo-wide beats the same role in a touched
        # component's stack preset: a project with `stack: python` would have lost the preset's
        # `bandit`, and `box_prove.component_gates` — which skips any gate the repo-wide map
        # already carries — would have stopped proving it exists at all. The client asked for
        # neither, and nothing would have said so.
        #
        # So before the default goes repo-wide, the command that WOULD have run for each component
        # is pinned to that component, where per-component precedence keeps it winning for its own
        # diffs. The floor then covers exactly the gap: diffs that reach no declared component,
        # which is where a repo-wide `security` was missing in the first place.
        for role in inherited:
            for comp in self.components.values():
                if role in comp.validation:
                    continue  # already explicit — the component's own value was always going to win
                preset_gate = load_preset(comp.stack).get("validate", {}).get(role)
                if preset_gate is not None:
                    # THE PRESET'S VALUE VERBATIM, not `as_gate(...)` of it, and a guard caught the
                    # difference. `box_prove.component_gates` returns whatever this map holds and
                    # is annotated `dict[str, str]`; its caller does not normalise (#99 §6.7), so
                    # converting the `python` preset's plain `"bandit -r . -ll -q"` into a `Gate`
                    # here would have handed `run_in_box` an object whose repr is not a command —
                    # a new instance of a live defect, introduced by the fix for another one.
                    # Verbatim also makes the invariant literal: consumers see the same object
                    # they saw before anything was inherited.
                    comp.validation[role] = preset_gate

        declared_in_file = "validation" in self.model_fields_set
        # A MAPPING BECOMES A `Gate` via the one function that knows both shapes. This value never
        # passes through pydantic validation — `validate_assignment` is off, so whatever is put
        # here is what every consumer gets — and a consumer reading `.advisory` off a raw dict
        # would get an AttributeError at the worst moment: inside a job, deciding whether to block.
        self.validation = {**self.validation,
                           **{role: as_gate(gate) for role, gate in inherited.items()}}
        if not declared_in_file:
            self.__pydantic_fields_set__.discard("validation")
        return self

    @property
    def declared_base_branch(self) -> str:
        """The base branch the FILE names, or `""` when it names none.

        `base_branch` has the schema default `"main"`, so `manifest.base_branch` is byte-identical
        whether a client wrote `base_branch: main`, wrote nothing, or created the file with
        `touch`. That is the three-answers collapse this contract's `declared_keys` was written
        about — and it cost a real defect: two callers re-synced their checkout whenever
        `manifest.base_branch` differed from the branch they had landed on, read the DEFAULT as a
        declaration, and re-cloned a `master` client at the literal `main`. The clone names nothing
        there, so the cache was deleted and the round degraded — on every ticket, hourly, having
        just resolved the right branch one line above.

        `""` IS THE USEFUL ANSWER, not a failure: it means "I have no opinion, keep what you have",
        which is exactly what a caller that already holds a correct checkout needs to hear.
        """
        return self.base_branch if "base_branch" in self.declared_keys() else ""

    def declared_keys(self) -> tuple[str, ...]:
        """The keys the FILE actually set, in the file's own vocabulary — sorted.

        THIRTY-ONE FIELDS AND NOT ONE REQUIRED, so `Manifest()` is a fully legal object that says
        nothing at all: it loads, `validate:` is `{}`, and `all([])` is True — which is how a
        project could reach auto-merge on a quality floor that was the empty set (#102, and the
        `all([])` half is `tests/test_the_floor_is_enforced_where_the_money_is.py`). Nothing on the
        model can tell those two worlds apart. `self.validation == {}` is byte-identical whether
        the client wrote `validate: {}` deliberately, wrote nothing, or created the file with
        `touch`. **Read, nothing there** and **never written** are different facts, and a caller
        that wants to say so out loud has to ask a question the field values cannot answer.

        THE FIELDS ARE STAYING OPTIONAL, and this method is the reason it costs nothing to keep
        them that way. Making them required was tried on the neighbouring contract and reverted —
        `contracts/project.py` carries the note: `Project.tracker` has a `default_factory` that
        several hundred tests inherit, and that many mechanical edits is that many chances to
        quietly change what a test asserts. The protection belongs at the seams that spend money
        (`policy/conformance.py::floor_reason`, before an agent pass) and at the seam a human runs
        before the first ticket (`doctor.py::_manifest`) — and a seam can only refuse what it can
        SEE. This is what it sees.

        WHY `model_fields_set` AND NOT A DIFF AGAINST `Manifest()`. `loader.load_manifest` builds
        this with `Manifest.model_validate(data, ...)`, so the set is exactly the YAML mapping's
        own keys. Diffing values against a fresh default instead cannot tell `merge_policy:
        human`, typed on purpose by someone who considered the choice, from the default nobody
        thought about — the very distinction this exists to make.

        The names are mapped back through the aliases because a human is going to go looking for
        them in their own file: the field is `validation`, the key they wrote and must find is
        `validate`. (A manifest built by `model_copy(update=...)` would also list the updated keys.
        No caller on the load path does that; if one appears, it is declaring those keys as far as
        this method is concerned, which is the honest reading anyway.)
        """
        fields = type(self).model_fields
        return tuple(sorted(
            (fields[name].alias or name) if name in fields else name
            for name in self.model_fields_set
        ))
