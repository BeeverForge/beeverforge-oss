"""Who is asking — as an axis, so SSO becomes a row rather than a rewrite (C-26, #55).

THE DEEPEST PROBLEM WAS NEVER THE ABSENCE OF SSO, IT WAS THE ABSENCE OF A SUBJECT. There were two
authorization models and they did not know about each other:

    panel   `BEEVERFORGE_PANEL_TOKEN`     a shared password. Everyone holding it is the same person,
    so
                                   *who approved that production release* had no answer at all.
                                   Unset meant fully open.
    Slack   `project.admins`       an allowlist of user ids per project; empty = read-only.

For an enterprise buyer that unanswerable question is audit, and it is the first one their security
review asks. Adding OIDC to the panel first would have implemented identity a second time, in the
one layer where it is most expensive to undo — E6 repeated one floor down. So the axis comes first
and a provider is a row in a registry.

A SUBJECT IS NOT AN ACTOR. `actions.Actor` is what an action runs on behalf of and carries a
DECISION (`admin`); a `Subject` is who a credential turned out to belong to, and carries no
decision at all. Keeping them apart is what stops a provider from being able to grant itself
permission: identity answers *who*, policy answers *may they*, and only the second one is allowed
to say yes.

WHAT EVERY IMPLEMENTATION OWES:

**`identify` returns None rather than guessing.** A credential that cannot be resolved is an
unknown caller, and an unknown caller who gets a plausible identity is worse than one who is
refused: the refusal is visible and the wrong identity is written into an audit line as fact.

**It never raises.** Its callers are request handlers and a chat listener. An identity provider
that throws takes down the door rather than closing it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

#: `via` for a caller nobody could identify. NOT an empty string: "" reads as a missing field and
#: gets logged, filtered and compared as one, while this is a positive fact about the request —
#: somebody acted and the deployment cannot say who.
ANONYMOUS = "anonymous"


@dataclass(frozen=True)
class Subject:
    """Who a credential belongs to. Says nothing about what they may do."""

    #: Stable id in the provider's own namespace: a Slack user id, an email, an OIDC `sub`.
    id: str
    #: What to write where a human reads it. Falls back to `id` when the provider has no name.
    display: str = ""
    #: Which provider resolved this — `local`, `slack`, `oidc`. `ANONYMOUS` when none could.
    via: str = ""
    #: Group or role names the provider asserts. Empty for providers that carry no groups; policy
    #: must work without them, because the first provider has none and the buyer's has dozens.
    groups: tuple[str, ...] = field(default_factory=tuple)
    #: The roles this credential's own row grants (ADR-0057 D3/D6): `admin` for a panel token,
    #: `operator` for a board token, `requester` for a product token, and whatever an invitation
    #: or an identity provider's group map resolves to. Not compared, so the shared panel token
    #: still equals `UNKNOWN` and the credential's grants are read by the policy.
    roles: tuple[str, ...] = field(default=(), compare=False)
    #: The theme and the language this person chose where they sign in, as the provider spells them;
    #: "" when it does not say. Read by `presentation`, which leaves out what it cannot read, and by
    #: nothing that decides: a taste is no part of who somebody is, so neither is compared.
    theme: str = field(default="", compare=False)
    language: str = field(default="", compare=False)

    @property
    def known(self) -> bool:
        """Whether anybody was actually identified.

        A named property rather than `bool(subject.id)` at each call site: "an anonymous caller"
        is the single most important condition in this module and it must be spelled the same way
        everywhere, or one door checks it and another does not."""
        return bool(self.id) and self.via != ANONYMOUS


#: The three doors the panel mounts for a provider that has a login (#33) — the OIDC row's
#: redirect, the local row's form — and the cookie the panel already reads. Named HERE, once,
#: because the page, the gate's 401 and the routes must agree on the spelling, and because
#: `local` and `oidc` both need them and neither may import the other.
LOGIN_PATH = "/auth/login"
CALLBACK_PATH = "/auth/callback"
LOGOUT_PATH = "/auth/logout"
REGISTER_PATH = "/auth/register"
TOKEN_COOKIE = "beeverforge_token"
#: The same credential when the panel is served over TLS (#271). A `__Host-` cookie is refused by
#: every browser unless it is `Secure`, has `Path=/` and names NO `Domain` — so no sibling host can
#: set one, which is exactly what a card's preview (ADR-0050 D7) must not be able to do. On plain
#: http the prefix cannot be used, and the plain name is kept.
SECURE_TOKEN_COOKIE = "__Host-beeverforge_token"

#: What a request carries when the deployment let it through without knowing who it was — the
#: legacy shared-token panel, and a local `beeverforge` invocation. Deliberately a real value
#: rather than None, so the audit line says "anonymous" instead of having no field.
UNKNOWN = Subject(id="", display="somebody with the panel token", via=ANONYMOUS)

#: The prefix a platform group carries when it confines its holder to one project. Only the
#: deployment's own configuration may assert one: an identity provider's group that names itself
#: `project:…` is dropped, and an invitation's `projects` and the OIDC map are the two sources.
PROJECT_GROUP_PREFIX = "project:"


def confinement_of(groups) -> frozenset[str] | None:
    """The projects `groups` confine their holder to, or None when no group names any.

    None and an empty set are different answers, as for scopes: None means nothing confined this
    subject, and a set (even empty, from a malformed `project:` group) means somebody did.
    """
    prefixed = [str(name) for name in (groups or ()) if str(name).startswith(PROJECT_GROUP_PREFIX)]
    if not prefixed:
        return None
    return frozenset(name[len(PROJECT_GROUP_PREFIX):].strip() for name in prefixed
                     if name[len(PROJECT_GROUP_PREFIX):].strip())


#: What a step-up answered. `satisfied` is the only one that lets anything proceed.
SATISFIED = "satisfied"
REFUSED = "refused"
EXPIRED = "expired"


@dataclass(frozen=True)
class StepUp:
    """The answer to "is this person who they were, right now?" — a result, never an exception.

    `status` is `satisfied`, `refused` (with a `reason`) or `expired` (they proved it, too long
    ago). `at` is when the person last proved it, epoch seconds; `within` the window asked for.
    Anything that is not `satisfied` is a no."""

    status: str
    reason: str = ""
    at: int = 0
    within: int = 0

    def holds(self, now: float) -> bool:
        """Whether this still counts at `now`: satisfied, and not older than its window."""
        return self.status == SATISFIED and now - self.at <= self.within

    def at_time(self, now: float) -> StepUp:
        """The same answer seen at `now`: a satisfied one older than its window is `expired`."""
        if self.status == SATISFIED and not self.holds(now):
            return StepUp(EXPIRED, f"the last confirmation was more than {self.within} seconds "
                          "ago — ask for the password again", self.at, self.within)
        return self


def refused(reason: str, *, within: int = 0) -> StepUp:
    return StepUp(REFUSED, reason, 0, within)


def ask_step_up(provider: object, subject: Subject, *, within: int,
                proof: str = "") -> StepUp | None:
    """Ask `provider` to step `subject` up, or None when it declares no `step_up` hook.

    NEVER RAISES, and a provider that fails answers `refused` — a failure is never an approval.
    `None` means ONLY "no hook": a hook that answers anything but a `StepUp` (`None`, `True`, a
    dict) is refused, because a caller reads `None` as "this provider cannot step up", and a
    broken provider must not pass for one that never offered (review of #1230, finding 1)."""
    hook = getattr(provider, "step_up", None)
    if hook is None:
        return None
    try:
        got = hook(subject, within=within, proof=proof)
    except Exception as exc:  # a provider's failure is a refusal, never an approval
        return refused(f"the identity provider could not check ({type(exc).__name__})",
                       within=within)
    if not isinstance(got, StepUp):
        return refused("the identity provider answered something that is not a step-up "
                       f"({type(got).__name__})", within=within)
    return got


@runtime_checkable
class IdentityProvider(Protocol):
    """One way of turning a credential into a person.

    WHAT A ROW MAY ALSO DECLARE, asked by `getattr` and never required — so this Protocol stays
    one method wide and a row that declares none of it keeps working:

      `open_to_everyone() -> bool`  nothing is configured, every request is permitted (absent =
                                    never);
      `login_path: str`             where a browser with no credential is sent (absent = nowhere);
      `unavailable() -> str`        one sentence when `identify` answered None WITHOUT being able
                                    to look — a store of its own that would not answer. The door
                                    then refuses with "cannot check" (503) instead of "you are
                                    nobody" (401). `None` still means what it says everywhere
                                    else; only a non-empty `str` is a declaration;
      `step_up(subject, *, within, proof="") -> StepUp`
                                    re-confirms the person within `within` seconds (absent = the
                                    provider cannot; see `ask_step_up`). `proof` is what the
                                    person presents again: the local provider's password, the
                                    OIDC provider's fresh id_token. It is a parameter because a
                                    step-up checks something the person hands over NOW, and
                                    without it that credential has no way to reach the provider;
                                    `ask_step_up` always passes it, so a hook must accept it.
                                    Asking has no side effect, so asking twice is safe.
    """

    def identify(self, *, credential: str, via: str = "") -> Subject | None:
        """Who this credential belongs to, or None when it belongs to nobody this can name.

        `credential` is whatever the transport carries: a bearer token, a signed assertion, a chat
        user id. `via` is the transport's own hint and providers may ignore it.

        NEVER RAISES — see the module docstring."""
        ...
