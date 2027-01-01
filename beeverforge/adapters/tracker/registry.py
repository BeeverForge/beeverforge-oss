"""Which tracker a project uses — resolved from config, never from an import.

Same seam as the harness registry, for the same reason and after the same discovery: the platform
was agnostic in its protocols and hardcoded in its composition root. `TrackerAdapter` has always
been a Protocol, and `GitHubIssuesTracker` was still constructed by name in a dozen places, so a
Jira deployment meant editing a dozen files rather than changing one value.

The pilot is Python on GitHub. That is a PILOT, not the shape of the product: the same platform is
sold to clients whose tickets live in Jira, and "agnostic" has to be structurally true before the
first of them arrives, not promised for later.

AN UNKNOWN KIND RAISES. Falling back to GitHub would have a Jira deployment quietly writing its
tickets into a repository nobody reads — the one failure worse than an unsupported tracker is a
supported-LOOKING one pointed at the wrong system.
"""

from __future__ import annotations

from collections.abc import Callable

from beeverforge import plugins
from beeverforge.adapters.abilities import TRACKER

# No default. Removing the model default alone would not have removed the GitHub default:
# these resolvers ended in `or DEFAULT_KIND`, so `kind: ""` still landed on GitHub AFTER the
# contracts change — and the kernel AST guard stayed green, because a provider registry is
# correctly outside its scope. Both had to land together or C-08 would have shipped a
# checkable claim that was still false.


def _github(project, **kw):
    from beeverforge.adapters.board.factory import declared_columns
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker
    from beeverforge.credentials import github_refusal

    options = (getattr(project.tracker, "options", None) or {})
    return GitHubIssuesTracker(
        project.tracker.repo or "",
        board_owner=options.get("board_owner"),
        board_number=options.get("board_number"),
        token=kw.get("token"),
        token_provider=kw.get("token_provider"),
        # with no token, never the machine's own login after a refusal (#742)
        refused="" if kw.get("token") else github_refusal(project, "tracker"),
        # the client's own column names (C-14) — same registry row the Jira status_map uses,
        # and PARSED where the board registry parses it (#231): this row handed the raw option
        # to a board that does `(columns or {}).items()` on it, so a deployment that declared
        # its names the only way `dict[str, str]` allows got an AttributeError out of
        # `build_tracker`.
        board_columns=declared_columns(project, options),
    )


def _jira(project, **kw):
    import json
    import logging

    from beeverforge.adapters.tracker.jira import JiraTracker

    log = logging.getLogger("beeverforge.tracker")
    options = (getattr(project.tracker, "options", None) or {})
    # `options` is dict[str,str] by contract, so the status map travels as a JSON string:
    #   status_map: '{"in_progress": "Em andamento", "done": "Concluído"}'
    # Without it every set_state is a no-op-with-warning — an audit found the whole state-mapping
    # feature unreachable because nothing ever passed the map in.
    status_map: dict[str, str] = {}
    raw = options.get("status_map", "")
    if raw:
        try:
            status_map = {str(k): str(v) for k, v in json.loads(raw).items()}
        except (ValueError, AttributeError) as exc:
            log.error("jira status_map for %s is not valid JSON (%s) — issues will NOT be "
                      "transitioned until it is fixed", getattr(project, "name", "?"), exc)
    # THE QUEUE A DEPLOYMENT NAMED WITH `pickup_status` IS THIS MAP'S `todo` (#502): the poller
    # pulls from it, and the board names every stage — the product role's queue among them — off
    # this map. See `board/factory.py::with_the_queue`.
    from beeverforge.adapters.board.factory import with_the_queue

    status_map = with_the_queue(project, options, status_map, option="status_map") or {}
    # THE VENDOR'S OWN CREDENTIAL, NEVER THE CALLER'S PROVIDER — the same refusal the forge
    # registry's Azure row makes, and it was missing here. `token_provider` on this axis WAS
    # always `factory._bot_token_provider`, the GitHub App minter, until #101: every caller
    # that had no explicit token passed it. Callers now pass the vendor row's own provider
    # (`factory.bot_token_provider_for`), which for this row is none. The refusal stays, since
    # a caller's provider is still the caller's resolution (docs/core/07-extensibility.md).
    # Honouring it meant the sweep that stopped handing this row a GitHub token as `token=`
    # simply changed which door the same token came in by — a fix that
    # only looks like one, which is worse than the gap. Found by adversarial review, 2026-08-20,
    # measured: a Jira project with no `JIRA_API_TOKEN` still built a `JiraTracker` whose token
    # was the minted `ghs_…`, before AND after the sweep.
    #
    # Jira's API token is static, named by the project's `token_env` or `_VENDOR_DEFAULT_ENV`, so a
    # provider would buy nothing even if it were this vendor's: nothing configured → None → the
    # adapter fails saying which variable to set, an honest error rather than a mystery 401.
    # Jira answers the empty token as an anonymous request (404 on the card, measured
    # 2026-10-19), so the saying is `jira._not_one_account`'s "no API token reached this
    # tracker … Set JIRA_API_TOKEN, or the variable the project's tracker.options.token_env
    # names." (#749). A caller that passes `token=` resolved it through
    # `credentials.tracker_token_for`, which used to fall back to the deployment's generic pair
    # when `JIRA_API_TOKEN` was unset, so a GitHub token reached Jira and read as "different
    # accounts" (measured on a Jira Cloud site, 2026-10-19); since #101 that resolution stops at
    # the vendor's own variable, so the token that reaches here is Jira's or None.
    #
    # A CALLER THAT PASSES NOTHING GETS THE SAME RESOLUTION (#843). This read `JIRA_API_TOKEN`
    # alone, so every reader that builds the row bare (`runtime/card_state._where`,
    # `runtime/endings.stamp_for`, `lifecycle/started`) read a project that names its own
    # `token_env` anonymously. The Azure row's client has always read the named variable itself.
    from beeverforge.credentials import axis_refusal, tracker_token_for

    # …AND NOT AFTER A REFUSAL (#822): `JIRA_API_TOKEN` is the step after the project's own
    # reference, and a refused reference ends the resolution, here as in `credentials`.
    refused = "" if kw.get("token") else axis_refusal(project, "tracker")
    token = kw.get("token") or (None if refused else tracker_token_for(project))
    return JiraTracker(
        # …and the sentence an anonymous answer gets says the refusal, not "Set JIRA_API_TOKEN",
        # which would send the operator to set a variable that is already set
        refused=refused,
        site=options.get("site", ""),
        # …and where its REST calls go when that is not the site (#1010): Atlassian's gateway,
        # `https://api.atlassian.com/ex/jira/<cloudId>`, the only base a service account's scoped
        # token is honoured on. Unset, the site. Browse links stay on the site either way.
        #   api_base: "https://api.atlassian.com/ex/jira/<cloudId>"
        api_base=options.get("api_base", ""),
        project_key=options.get("project_key") or project.tracker.repo or "",
        email=options.get("email", ""),
        token=token,
        status_map=status_map,
        issue_type=options.get("issue_type", "Task"),
        # THE SITE'S OWN NAME for "closed, and the work was not done" (#203) — `Won't Do` on one
        # site, `Não será feito` on the next, absent on a third. No default here either: unset is
        # a state the row handles by name (`JiraTracker.close_ticket`), and a literal would be a
        # resolution most sites do not have.
        #   not_delivered_resolution: "Won't Do"
        # SEVERAL may be named, as a JSON list; each reads as not delivered, the first is written:
        #   not_delivered_resolution: '["Won't Do", "Obsolete"]'
        not_delivered_resolution=options.get("not_delivered_resolution", ""),
        # THE SITE'S OWN NAME for its Duplicate resolution, for the work-item history (#934);
        # unset is Jira's own `Duplicate`, matched without case.
        #   duplicate_resolution: "Duplicado"
        duplicate_resolution=options.get("duplicate_resolution", ""),
        # …or its STATUS for the same thing, where the site says it with a column of its own — the
        # only way a team-managed project has. Beside the resolution and not inside `status_map`:
        # that map is keyed by the states a job can be in, and this is a word of the close.
        #   not_delivered_status: "Cancelado"
        not_delivered_status=options.get("not_delivered_status", ""),
        # …and the status its workflow creates a new issue in (#543): Jira publishes it only to an
        # administrator, and a workflow with two statuses an issue could start in is not read
        # without it. `JiraProjectBoard.intake_column` checks it against the type's statuses.
        #   intake_status: "A Fazer"
        intake_status=options.get("intake_status", ""),
        # …and the project's slice of a Jira project it shares with other registry projects
        # (#752): a JQL condition ANDed onto every board read and onto `find_ticket`. Unset, the
        # whole Jira project, as before. Single-quoted in YAML, because JQL quotes with `"`.
        #   scope_jql: 'labels = "bf-api"'
        scope_jql=options.get("scope_jql", ""),
        # …and what a ticket the factory CREATES carries to land inside that slice (#105): labels
        # as a JSON list, and a component. Unset, the create is what it was.
        #   scope_labels: '["bf-api"]'
        #   scope_component: "API"
        scope_labels=options.get("scope_labels"),
        scope_component=options.get("scope_component", ""),
        # for the one note the row writes in its own name — see `JiraTracker.language`
        language=getattr(project, "language", None),
    )


def _azure_devops(project, **kw):
    from beeverforge.adapters.azure_devops import coordinates
    from beeverforge.adapters.forge.registry import repo_of
    from beeverforge.adapters.tracker.azure_devops import AzureBoardsTracker

    options = (getattr(project.tracker, "options", None) or {})
    # `state_map` travels as a JSON string for the same reason Jira's `status_map` does — options
    # is dict[str,str] by contract:
    #   state_map: '{"in_progress": "Doing", "needs_action": "Needs Action", "done": "Done"}'
    # `needs_review` is answered by this map alone (no category means it); unnamed, a pull request
    # waiting for a person's review takes `needs_action`'s state (#753).
    # Unlike Jira this is optional: Azure DevOps publishes each state's CATEGORY, so an
    # unconfigured deployment still moves cards correctly for every bucket the vendor classifies.
    state_map = _json_map(options.get("state_map", ""), project, "state_map")
    # THE VENDOR'S OWN CREDENTIAL, NEVER THE CALLER'S PROVIDER — the same refusal the forge
    # registry's Azure row makes, and it was missing here. `token_provider` on this axis WAS
    # always `factory._bot_token_provider`, the GitHub App minter, until #101: every caller
    # that had no explicit token passed it. Callers now pass the vendor row's own provider
    # (`factory.bot_token_provider_for`), for this row its own resolution's (an `az` login),
    # never the minter. The refusal stays, since a caller's provider is still the caller's
    # resolution (docs/core/07-extensibility.md). Honouring it meant the sweep that stopped
    # handing this row a GitHub token as `token=` simply changed which door the same token
    # came in by — a fix that
    # only looks like one, which is worse than the gap. Found by adversarial review, 2026-08-20,
    # measured: a Jira project with no `JIRA_API_TOKEN` still built a `JiraTracker` whose token
    # was the minted `ghs_…`, before AND after the sweep.
    #
    # AND NOTHING ELSE IS NEEDED HERE. The shared `AzureDevOpsClient` below reads the variable this
    # project NAMES (`options.token_env`, default `AZURE_DEVOPS_PAT`) on its own — measured, both
    # the default and a named one. A `or token_for(options)` on this line would look like the fix
    # and change no answer, which is the shape this whole card is about; the caller's explicit
    # token is passed through because it is the one thing the client cannot know about.
    token = kw.get("token")
    organization, ado_project = coordinates(project, ref=getattr(project, "tracker", None))
    return AzureBoardsTracker(
        # ONE HOME FOR THIS SPELLING (`adapters/azure_devops.py::coordinates`). Four registries
        # each carried a copy promising the other three would move with it; two had already
        # drifted, and a drift here means the axes resolve to DIFFERENT ADO projects.
        organization=organization,
        project=ado_project,
        # `options` travels too: with no explicit token the shared client reads the variable this
        # project NAMES in `token_env`, so a credential never has to pass through the registry
        token=token,
        work_item_type=options.get("work_item_type", "Issue"),
        state_map=state_map,
        options=options,
        # for the one note the row writes in its own name — see `AzureBoardsTracker.language`
        language=getattr(project, "language", None),
        # the repository a bare card belongs to, as the board says it (`board/factory.py`)
        default_repo=(f"{ado_project}/{repo_of(project)}" if repo_of(project) else ""),
    )


def _json_map(raw: str, project, field: str) -> dict[str, str]:
    """A JSON-encoded option, or {} — never a crash and never a silent empty.

    A malformed map is LOGGED AS AN ERROR rather than swallowed: it degrades a state change into a
    no-op, and a no-op nobody was told about is a card that stops moving for a reason no one can
    see."""
    import json
    import logging

    if not raw:
        return {}
    try:
        return {str(k): str(v) for k, v in json.loads(raw).items()}
    except (ValueError, AttributeError) as exc:
        logging.getLogger("beeverforge.tracker").error(
            "%s for %s is not valid JSON (%s) — work items will NOT be transitioned by it until "
            "it is fixed", field, getattr(project, "name", "?"), exc)
        return {}


def _local(project, **kw):
    """The board the platform itself holds, in `board.db` (ADR-0049 D1).

    IT TAKES THE PROJECT'S NAME, not a `repo`, and the difference is the design. Every other row
    here is pointed at somebody else's object — `owner/name`, a Jira key, an organization — while
    this one's cards live in a file this deployment owns, keyed by the project the registry already
    names. `tracker.repo` is still written by the doors (four consumers need it non-empty) and is
    still the project's own name, so nothing downstream has to learn a new shape."""
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.runtime.card_repo import _is_default_repo

    options = (getattr(project.tracker, "options", None) or {})
    return LocalTracker(
        getattr(project, "name", "") or (project.tracker.repo or ""),
        db_path=options.get("board_db") or None,
        token=kw.get("token"),
        token_provider=kw.get("token_provider"),
        home=(getattr(getattr(project, "forge", None), "repo", "")
              or getattr(project.tracker, "repo", "") or ""),
        is_home=lambda repo: _is_default_repo(project, repo),
        language=getattr(project, "language", None),
    )


#: THIS ROW KEEPS EACH CARD'S REPOSITORY (`tracker/base.py::HoldsTheRepository`), said on the
#: builder so that nobody builds a hosted row to learn that it does not.
_local.holds_the_repository = True  # type: ignore[attr-defined]


#: WHAT AN ACTION MAY WRITE TO THIS ROW'S OPTIONS (#1010), each with its shape: `text`, a `url`
#: (plain https with a host: the credential is sent there), a `key` (upper-case, put unquoted
#: into a query or a path), a `stage_map` (a JSON object of the core's stages to the site's own
#: names, merged stage by stage), a `string_map` (a JSON object of non-empty names to names, no
#: name twice ignoring case, replacing the one held), an `identity` (only `workload`, the
#: machine's own identity) or a `credential` (the NAME of what holds one, never its value).
#: Declared on the builder, as a board row's words are (`board/factory.py`):
#: `project_set_tracker_options` reads it off the row, so the action names no vendor's option and
#: a stranger's tracker declares its own. A row that declares nothing takes nothing through that
#: action. Every key here is one the builder above reads, and `token_env` the one the credential
#: resolution reads — a test holds the two sides equal.
_jira.settable_options = {  # type: ignore[attr-defined]
    "site": "url", "api_base": "url", "email": "text", "project_key": "key",
    "issue_type": "text", "intake_status": "text", "scope_jql": "text", "scope_labels": "text",
    "scope_component": "text", "status_map": "stage_map", "not_delivered_status": "text",
    "not_delivered_resolution": "text", "duplicate_resolution": "text",
    "token_env": "credential",
}

#: The Azure row's (#1219). Every key here is read by its tracker, its board or the one credential
#: resolution (`azure_devops.credential_source`), and a test holds each key to a reader. Not the
#: reverse: those readers also read the coordinates and `work_item_type`, which registration
#: writes.
_azure_devops.settable_options = {  # type: ignore[attr-defined]
    "team": "text", "board": "text", "areas": "string_map",
    "columns": "stage_map", "state_map": "stage_map", "scope_epic": "text",
    "identity": "identity", "identity_client_id": "text", "token_env": "credential",
}

#: WHAT THIS ROW SAYS WHEN IT CANNOT WRITE A FORECAST DATE (#511): the GitHub row is the one that
#: owns a board with typed date fields, so the words naming that board live here and are asked
#: through `plugins.sentence`; a row that declares nothing gets the generic sentence, which names
#: no vendor.
_github.when_unwritable = (  # type: ignore[attr-defined]
    "tracker cannot write a date field: a GitHub Projects board with a date field is the one "
    "supported today")


#: kind → builder. Adding a tracker is ONE entry here plus its module; a test asserts that no call
#: site anywhere goes back to naming a concrete class.
TRACKERS: dict[str, Callable[..., object]] = {
    "local": _local,
    "github": _github,
    "jira": _jira,
    # spelled like the shared client's module (`beeverforge/adapters/azure_devops.py`) so one kind
    # names
    # this vendor on every axis it appears on
    "azure_devops": _azure_devops,
}


def tracker_row(kind: str) -> Callable[..., object] | None:
    """The row a tracker kind is built by — built-in or an add-on's — or None for a kind nobody
    implements. Found the way `build_tracker` finds it, and not called."""
    kind = (kind or "").strip().lower()
    return TRACKERS.get(kind) or plugins.builder('tracker', kind, builtin=TRACKERS)


def known_trackers() -> list[str]:
    """The tracker kinds this build implements, the installed add-ons' included."""
    return plugins.known('tracker', TRACKERS)


def settable_options(kind: str) -> dict[str, str]:
    """`{option: shape}` an action may write to a tracker of `kind` (#1010) — what its row
    declares as `settable_options`, `{}` for a row that declares none or a kind with no row."""
    declared = getattr(tracker_row(kind), "settable_options", None)
    if not isinstance(declared, dict):
        return {}
    return {str(k): str(v) for k, v in declared.items()}


def tracker_kind(project) -> str:
    tracker = getattr(project, "tracker", None)
    return (getattr(tracker, "kind", "") or "").strip().lower()


def holds_the_repository(project) -> bool:
    """Whether the project's tracker keeps the repository of each card beside it
    (`tracker/base.py::HoldsTheRepository`) — its row's own declaration, read without building
    it. False for a project with no tracker, and for a kind nobody implements."""
    return TRACKER.ask(tracker_row(tracker_kind(project)), "holds_the_repository", False) is True


def build_tracker(project, *, token=None, token_provider=None):
    """The project's tracker. Raises on an unknown kind — never guesses a provider.

    With neither a `token` nor a `token_provider`, the factory's own provider is used
    (`factory.provider_of_its_own`); either one passed is what the tracker uses."""
    kind = tracker_kind(project)
    builder = TRACKERS.get(kind) or plugins.builder('tracker', kind, builtin=TRACKERS)
    if builder is None:
        _known = ', '.join(plugins.known('tracker', TRACKERS))
        raise ValueError(
            f"unknown tracker {kind!r} — known: {_known}. Refusing to fall "
            f"back to a default: a deployment whose tickets live elsewhere would have this "
            f"one silently writing into a repository nobody reads."
        )
    if not token and token_provider is None:
        from beeverforge.factory import provider_of_its_own

        token_provider = provider_of_its_own(project, "tracker")
    return builder(project, token=token, token_provider=token_provider)
