"""WHERE a harness talks, and what it needs to get there.

The third question on this axis. `harness_kind` says which CLI, `model_for` says what it runs, and
this says which host it reaches — because for an enterprise client those are three independent
answers. The same `claude` binary talks to `api.anthropic.com`, to a Bedrock runtime endpoint in
the client's own AWS account, or to a gateway that fronts an Azure/Foundry deployment, purely on
the strength of environment variables. Which one is a client decision, and until now nothing here
could express it.

THE DEFECT THIS CLOSES. `box_prove` probed a hardcoded `https://api.anthropic.com/v1/messages`,
and that proof is what gates pickup. So:

  * a Bedrock client on a restricted network — the first one is exactly this — would be REFUSED
    pickup because a host their harness never contacts is blocked, with the failure blaming a
    network that is doing its job;
  * a client whose proxy allows `api.anthropic.com` but not their own Bedrock endpoint would PASS
    the proof and die on the first real agent call, at agent prices;
  * a Codex or Kimi deployment was being proven against Anthropic's API in either direction.

`box.env`'s own docstring already named the Bedrock and gateway routes as the reason it exists.
The mechanism was declared ready while the proof that gates pickup still assumed one vendor.

WHAT IS ASSERTED HERE IS ONLY WHAT IS CERTAIN. A required-variable list that is too eager blocks
pickup for a deployment that would have worked — the same damage as the bug, wearing a helmet. So
a route requires a variable only where its absence CANNOT work (Bedrock genuinely cannot resolve
an endpoint without a region), and everything merely likely goes in the remedy text instead. AWS
credentials are the clearest case: a task role delivers them with no variable set at all, so
demanding one would fail the deployments that are configured best.

`BEEVERFORGE_HARNESS_ENDPOINT` overrides the HOST, because no table here can enumerate a private
VPC endpoint or an on-prem gateway, and a guess that blocks pickup is worse than an admitted gap.
It overrides nothing else (#1235): the route the harness takes keeps the variables it needs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace

#: The operator's escape hatch: a route nobody here anticipated.
ENDPOINT_OVERRIDE = "BEEVERFORGE_HARNESS_ENDPOINT"


@dataclass(frozen=True)
class AuthRoute:
    """How the configured harness will actually reach a model."""

    #: `bedrock`, `gateway`, `anthropic`… — named in findings, so a human reads a route not a URL.
    name: str
    #: The URL to probe for reachability. EMPTY means "not known" — say so, never guess.
    endpoint: str = ""
    #: Groups of alternatives. Each group needs at least ONE of its names present in the box.
    requires: tuple[tuple[str, ...], ...] = ()
    #: What to do when this route is incomplete. Always concrete, always about `box.env`.
    remedy: str = ""
    #: Names that could not be resolved, so the endpoint could not be built.
    unresolved: tuple[str, ...] = field(default_factory=tuple)
    #: Names the box carries when a value answers for them, and that no check demands: a credential
    #: that a box can do without (Entra ID, a task role) and the model ids a provider needs. A name
    #: with no value behind it crosses nothing, so listing one is how a credential held in a mounted
    #: file (#742) reaches a box that is built from names, without a check on the worker's own
    #: environment that would never find it.
    optional: tuple[str, ...] = ()
    #: For `declared` only: the name of the route the harness takes under the declared endpoint.
    via: str = ""
    #: How the harness signs in on a route that has more than one way: `key`, `entra` or `ambient`
    #: (`FOUNDRY_CREDENTIALS`). Empty on a route that has one. Read by the proofs, so the line they
    #: print says which credential they proved (#1236).
    credential: str = ""

    @property
    def taken(self) -> str:
        """The route the harness takes: this one's name, or under `declared` the one it replaces."""
        return self.via or self.name

    def missing(self, present: dict[str, str] | None) -> list[str]:
        """Which requirement GROUPS are unsatisfied, rendered as the names that would satisfy each.

        Takes what is present INSIDE THE BOX, not on the worker: the worker holding a variable that
        `box.env` does not carry through is precisely the misconfiguration this catches, and it is
        invisible from the worker's own environment."""
        env = present or {}
        return [" or ".join(group) for group in self.requires
                if not any((env.get(name) or "").strip() for name in group)]


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() not in ("", "0", "false", "no")


#: What a Foundry box carries beyond what the route requires (#1235): the credential in use and the
#: model ids its aliases resolve to, which are the deployment's own names and mean nothing to
#: another provider. The key is not required because Entra ID credentials inside the box
#: authenticate with no variable set, and a box that holds one is the better configured. It is
#: CARRIED all the same: a key-based deployment is refused by Foundry without it, and the rehearsal
#: box is built from names, so a name left off this list is a credential the round cannot use.
FOUNDRY_OPTIONAL = ("ANTHROPIC_FOUNDRY_API_KEY", "ANTHROPIC_DEFAULT_OPUS_MODEL",
                    "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL")

#: THE WAYS A CLAUDE CODE PROJECT SIGNS IN TO FOUNDRY (#1236), as `AuthRoute.credential` says them:
#:
#:   key      `ANTHROPIC_FOUNDRY_API_KEY`, the one a resource with local authentication on accepts
#:   entra    an Entra ID token the worker mints for the project that names
#:            `ANTHROPIC_FOUNDRY_AUTH_TOKEN` in its `box.env` (`credential/foundry.py`), or one the
#:            deployment supplies under that name — the CLI sends it in preference to the key
#:   ambient  neither is named: the harness walks the SDK's default credential chain INSIDE the box,
#:            which only a box that holds an identity of its own can answer
FOUNDRY_CREDENTIALS = ("key", "entra", "ambient")


def _foundry_credential(project, e: dict[str, str]) -> str:
    """Which of `FOUNDRY_CREDENTIALS` `project` takes. The box is handed what `box.env` names and
    nothing else, so it is the project's naming of the token (or the key) that makes it the
    project's credential — a key only the worker holds reaches no job box, and is not reported as
    one; a route read with no project (the machine's own) reads the worker's environment instead."""
    from beeverforge.adapters.credential import foundry

    named = set(getattr(getattr(project, "box", None), "env", None) or ())
    held = lambda name: bool((e.get(name) or "").strip())  # noqa: E731
    if foundry.AUTH_TOKEN_ENV in named or (project is None and held(foundry.AUTH_TOKEN_ENV)):
        return "entra"
    if foundry.API_KEY_ENV in named or (project is None and held(foundry.API_KEY_ENV)):
        return "key"
    return "ambient"


def _with_its_credential(route: AuthRoute, credential: str) -> AuthRoute:
    """`route`, saying which of `FOUNDRY_CREDENTIALS` it takes (#1236).

    THE TOKEN'S NAME IS CARRIED ONLY FOR A PROJECT THAT CHOSE IT: the CLI sends a token in
    preference to the key, so a name carried for a key project would move it onto the machine's
    identity without anybody having said so. And a project that has not chosen it is told how."""
    from beeverforge.adapters.credential import foundry

    if credential == "entra":
        return replace(route, credential=credential,
                       optional=(*route.optional, foundry.AUTH_TOKEN_ENV))
    return replace(route, credential=credential,
                   remedy=route.remedy + f". Or name {foundry.AUTH_TOKEN_ENV} to have the worker "
                                         f"mint an Entra ID token for the box "
                                         f"(docs/setup/foundry.md)")


#: Where each harness talks when nothing redirects it. Empty string = we do not know, and an
#: honest gap beats a guessed host that refuses pickup.
DEFAULT_ENDPOINTS: dict[str, str] = {
    "claude_code": "https://api.anthropic.com/v1/messages",
    "codex": "https://api.openai.com/v1/models",
    # Moonshot serves `.ai` and `.cn` estates and the CLI has never been run against either from
    # here, so this stays unknown rather than blocking a deployment on a coin flip.
    "kimi": "",
}


def declared_route(project) -> str:
    """The route a project's REGISTRY ENTRY determines, for a reader that cannot see the box.

    `resolve_route` answers from an ENVIRONMENT, and that is right for the worker and for
    `box prove`, which run where the harness runs. The panel does not. Its container carries none
    of the discriminating variables — `panel_apprunner.tf` and `panel_service.tf` enumerate its
    environment and there is no `CLAUDE_CODE_USE_BEDROCK`, no `ANTHROPIC_BASE_URL`, no harness
    credential at all — so every branch of `resolve_route` was invisible to it and it fell through
    to the last one and reported `anthropic`. A vendor name reached by ABSENCE, rendered
    identically to a resolved one: a Bedrock client's operator reads "auth: anthropic" and goes to
    ask their security team to open a host their deployment never contacts. Exactly the belief
    this module was written to end, restated by the surface meant to display it.

    So this answers from what the panel CAN see, and the registry does determine it:

      * for `opencode` the provider IS the model's prefix, and the model is a registry value;
      * otherwise the box can only receive what `box.env` NAMES, so a project that names no
        Bedrock or gateway variable cannot be taking those routes — there is no channel for the
        credential to arrive through;
      * anything else is admitted as unknown rather than guessed.
    """
    from beeverforge.adapters.agent.registry import harness_kind, model_for

    if harness_kind(project, "executor") == "opencode":
        model = model_for(project, "executor") or ""
        provider = model.split("/", 1)[0].strip().lower() if "/" in model else ""
        return {"amazon-bedrock": "bedrock", "anthropic": "anthropic",
                "azure": "azure", "openai": "openai"}.get(provider, "")

    names = set(getattr(getattr(project, "box", None), "env", None) or ())
    for var, route in (("CLAUDE_CODE_USE_FOUNDRY", "foundry"),
                       ("CLAUDE_CODE_USE_BEDROCK", "bedrock"),
                       ("ANTHROPIC_BASE_URL", "gateway"),
                       ("CLAUDE_CODE_USE_VERTEX", "vertex")):
        if var in names:
            return route
    # Nothing named means nothing else can reach the box: the two Anthropic-direct variables are
    # the only ones passed through by default (`container.py::_AUTH_ENV_VARS`), so this is a
    # conclusion rather than a fallback.
    return "anthropic" if project is not None else ""


def _opencode_route(project, e: dict[str, str], *, role: str = "executor") -> AuthRoute:
    """OpenCode names its provider in the MODEL — `-m amazon-bedrock/anthropic.claude-…` — so for
    this harness the route is a property of `model:`, which is exactly the point of it: the same
    binary reaches a different provider by configuration alone.

    The provider ids are the observed ones (`opencode models`), including the detail that it is
    `amazon-bedrock` and not `bedrock`. An unrecognised prefix is left unknown rather than guessed;
    OpenCode's catalogue runs to 180 providers and this table will never be complete.

    `role` because a project may run one harness for the executor and another for the roles, and
    reading the executor's model to answer a question about the tech-lead's would name the wrong
    provider — silently, since both answers are well-formed.
    """
    from beeverforge.adapters.agent.registry import model_for

    model = model_for(project, role) or ""
    provider = model.split("/", 1)[0].strip().lower() if "/" in model else ""

    if provider == "anthropic":
        return AuthRoute(name="opencode/anthropic", endpoint=DEFAULT_ENDPOINTS["claude_code"],
                         requires=(("ANTHROPIC_API_KEY",),),
                         remedy="name ANTHROPIC_API_KEY in the project's `box.env`")
    if provider == "openai":
        return AuthRoute(name="opencode/openai", endpoint=DEFAULT_ENDPOINTS["codex"],
                         requires=(("OPENAI_API_KEY",),),
                         remedy="name OPENAI_API_KEY in the project's `box.env`")
    if provider == "amazon-bedrock":
        region = (e.get("AWS_REGION") or e.get("AWS_DEFAULT_REGION") or "").strip()
        return AuthRoute(
            name="opencode/bedrock",
            endpoint=f"https://bedrock-runtime.{region}.amazonaws.com" if region else "",
            requires=(("AWS_REGION", "AWS_DEFAULT_REGION"),),
            unresolved=() if region else ("AWS_REGION",),
            remedy="name AWS_REGION in the project's `box.env`, plus whatever delivers AWS "
                   "credentials inside the box",
        )
    if provider == "azure":
        # Foundry resources answer on more than one host shape and none was verified live, so the
        # endpoint stays unknown and the operator names it. A guessed host would refuse pickup.
        return AuthRoute(
            name="opencode/azure", endpoint="",
            requires=(("AZURE_RESOURCE_NAME",), ("AZURE_API_KEY",)),
            remedy="name AZURE_RESOURCE_NAME and AZURE_API_KEY in the project's `box.env`, and "
                   f"set {ENDPOINT_OVERRIDE} to the resource's host so reachability is proven "
                   "rather than assumed",
        )
    return AuthRoute(
        name="opencode", endpoint="",
        remedy=f"`model:` is {model!r} — set it to `provider/model` (e.g. "
               f"`amazon-bedrock/anthropic.claude-sonnet-4-5-20250929-v1:0`) so the route is "
               f"known, or set {ENDPOINT_OVERRIDE} to the host it talks to"
        if model else
        f"`model:` is unset, so no provider is chosen and no endpoint can be proven — set it to "
        f"`provider/model`, or set {ENDPOINT_OVERRIDE}",
    )


def resolve_route(project=None, env: dict[str, str] | None = None, *,
                  role: str = "executor") -> AuthRoute:
    """The route the configured harness will take for this project.

    Read from the WORKER's environment, which is where a deployment's harness credentials are
    configured; `box.env` is what carries the chosen names into the box, and whether it actually
    did is a separate finding (see `AuthRoute.missing`).

    `role` because `harness:` and `model:` are per-role: a project may run `codex` for the executor
    and `claude_code` for the tech-lead, and every caller before this one happened to want the
    executor. A caller asking about a different role and silently receiving the executor's route
    gets a well-formed answer about the wrong harness — which is how the backfill came to report
    "no harness credential on this machine" to deployments that had one (2026-08-29).
    """
    e = os.environ if env is None else env

    route = _route_the_harness_takes(project, e, role=role)
    override = (e.get(ENDPOINT_OVERRIDE) or "").strip()
    return _declared(route, override) if override else route


def _declared(route: AuthRoute, endpoint: str) -> AuthRoute:
    """The route the harness takes, with the operator's host in place of the one this module
    resolves or admits it does not know.

    THE OVERRIDE REPLACES THE ENDPOINT AND NOTHING ELSE (#1235). It used to be answered before the
    harness was read, with no `requires` at all, so a deployment that set it (the only way to make
    the worker name a Foundry host until #245 gave Foundry its own route) had a route that
    required, and carried, no name: the rehearsal box is built from the route's names, held no
    provider variable, and Claude Code called the Anthropic API instead of the resource. The host
    is the one thing the operator declared; the variables that reach it are still the route's."""
    remedy = f"{ENDPOINT_OVERRIDE} names this endpoint explicitly"
    if route.requires:
        remedy += (f"; it replaces the host and nothing else, so the {route.name} route still "
                   f"needs what it needed: {route.remedy}")
    return replace(route, name="declared", endpoint=endpoint, unresolved=(), remedy=remedy,
                   via=route.name)


def _route_the_harness_takes(project, e: dict[str, str], *, role: str) -> AuthRoute:
    """`resolve_route` without the operator's override: the route the environment `e` selects."""
    from beeverforge.adapters.agent.registry import harness_kind

    kind = harness_kind(project, role)

    if kind == "claude_code":
        if _truthy(e.get("CLAUDE_CODE_USE_FOUNDRY")):
            # Claude Code reaches Claude on Microsoft Foundry natively, with no gateway. The
            # switch decides, so a subscription token on the worker cannot turn it back into
            # `anthropic`. The API key is not required: Entra ID credentials inside the box
            # authenticate with no variable set, and demanding one would refuse that deployment.
            resource = (e.get("ANTHROPIC_FOUNDRY_RESOURCE") or "").strip()
            base_url = (e.get("ANTHROPIC_FOUNDRY_BASE_URL") or "").strip()
            endpoint = base_url or (f"https://{resource}.services.ai.azure.com" if resource else "")
            route = AuthRoute(
                name="foundry", endpoint=endpoint,
                requires=(("CLAUDE_CODE_USE_FOUNDRY",),
                          ("ANTHROPIC_FOUNDRY_RESOURCE", "ANTHROPIC_FOUNDRY_BASE_URL")),
                optional=FOUNDRY_OPTIONAL,
                unresolved=() if endpoint else ("ANTHROPIC_FOUNDRY_RESOURCE",),
                remedy="Foundry needs CLAUDE_CODE_USE_FOUNDRY and ANTHROPIC_FOUNDRY_RESOURCE (or "
                       "ANTHROPIC_FOUNDRY_BASE_URL) in the project's `box.env`. Name "
                       "ANTHROPIC_FOUNDRY_API_KEY too; without a key the box must hold Entra ID "
                       "credentials instead",
            )
            return _with_its_credential(route, _foundry_credential(project, e))
        base = (e.get("ANTHROPIC_BASE_URL") or "").strip()
        if base:
            # An LLM gateway: the harness speaks its native protocol and the gateway does the
            # translating. Foundry is not this — Claude Code reaches it natively (above).
            return AuthRoute(
                name="gateway", endpoint=base,
                requires=(("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"),),
                remedy="name ANTHROPIC_BASE_URL and the gateway's key variable in the project's "
                       "`box.env` — the worker holding them is not enough, they have to reach "
                       "INSIDE the box where the harness runs",
            )
        if _truthy(e.get("CLAUDE_CODE_USE_BEDROCK")):
            region = (e.get("AWS_REGION") or e.get("AWS_DEFAULT_REGION") or "").strip()
            return AuthRoute(
                name="bedrock",
                endpoint=f"https://bedrock-runtime.{region}.amazonaws.com" if region else "",
                requires=(("CLAUDE_CODE_USE_BEDROCK",), ("AWS_REGION", "AWS_DEFAULT_REGION")),
                unresolved=() if region else ("AWS_REGION",),
                remedy="Bedrock needs CLAUDE_CODE_USE_BEDROCK and a region in the project's "
                       "`box.env`, plus whatever delivers AWS credentials inside the box. If the "
                       "account's model access is region-prefixed, `model:` in the registry has "
                       "to carry that inference profile — a bare model id is rejected",
            )
        if _truthy(e.get("CLAUDE_CODE_USE_VERTEX")):
            region = (e.get("CLOUD_ML_REGION") or e.get("VERTEX_REGION") or "").strip()
            return AuthRoute(
                name="vertex",
                endpoint=f"https://{region}-aiplatform.googleapis.com" if region else "",
                requires=(("CLAUDE_CODE_USE_VERTEX",), ("CLOUD_ML_REGION", "VERTEX_REGION")),
                unresolved=() if region else ("CLOUD_ML_REGION",),
                remedy="Vertex needs CLAUDE_CODE_USE_VERTEX and a region in the project's "
                       "`box.env`, plus whatever delivers Google credentials inside the box",
            )
        return AuthRoute(
            name="anthropic", endpoint=DEFAULT_ENDPOINTS["claude_code"],
            requires=(("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"),),
            remedy="the box passes these two through by default; if neither is set on the worker "
                   "the harness has no credential at all",
        )

    if kind == "opencode":
        return _opencode_route(project, e, role=role)

    return AuthRoute(name=kind, endpoint=DEFAULT_ENDPOINTS.get(kind, ""),
                     remedy=f"no endpoint is known for harness {kind!r} — set "
                            f"{ENDPOINT_OVERRIDE} to the host it talks to and reachability "
                            f"becomes provable instead of assumed")
