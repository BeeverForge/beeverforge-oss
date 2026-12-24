"""The identity provider a deployment has before it buys one (C-26, #55).

PER-PERSON TOKENS, FROM THE DEPLOYMENT'S OWN CONFIGURATION. `BEEVERFORGE_PANEL_TOKENS` names
one secret
per person:

    BEEVERFORGE_PANEL_TOKENS="s3cret-a:alice:Alice Ferreira,s3cret-b:bob:Bob Nakamura"

That is not SSO and does not pretend to be. What it does is make the panel able to answer *who
approved that production release* using the machinery a deployment already has — an environment
variable delivered from SSM — instead of waiting for an identity provider to be procured.

THE LEGACY SHARED TOKEN STILL WORKS, AND IS REPORTED AS WHAT IT IS. `BEEVERFORGE_PANEL_TOKEN`
remains
valid, because breaking every existing deployment's panel to close an audit gap would close it by
locking everyone out. But a caller who presents it resolves to `UNKNOWN` rather than to a person,
so the gap appears in the audit line as the word `anonymous` instead of being invisible. A hole
you can grep for is a different thing from a hole nobody can see.

NO ORDERING AMBIGUITY: the per-person map is consulted first. A deployment that sets both is one
mid-migration, and during that window a person with their own token must be recognised as
themselves rather than as whoever also knows the shared one.

AND PEOPLE REGISTERED BY INVITATION (#33). The environment map is the operator's; the tenth person
does not get an SSM parameter changed to be able to say yes to a requirement. `people.py` keeps
the people an operator INVITED — a one-time link, a name and a credential chosen on first use, who
vouched for them recorded — and their sessions, in the store the worker and the panel share. A
session token resolves here between the per-person rows and the shared ones: narrower than a
password everybody knows, and a row the operator did not type by hand.

AND WHEN THAT STORE CANNOT BE READ, THIS ROW SAYS SO — IT DOES NOT ANSWER "NOBODY". The store
raises `StoreUnreadable`; here that becomes three honest answers and one declaration. The door
is NOT open (`open_to_everyone` is False: "I cannot tell whether anybody is registered" is not
"nothing is configured"), a session is NOT resolved, no login page is drawn — and `unavailable()`
says, in one sentence, that the last answer was given WITHOUT the store, so the panel can refuse
with "cannot check" (503) instead of "you are nobody" (401), which would send a signed-in person
to sign in again against a store that cannot record it. A credential from the environment does
not need the store and keeps resolving. The provider is built per request, so the next request
reads again and recovers by itself.

AND A CLOSING VARIABLE ITS CREDENTIAL STORE REFUSES CLOSES THE DOOR TO EVERYBODY (review of #822).
The variables are read through the credential store (#742), and a refused one — a file the store
will not trust, a store that cannot be read, a kind nobody installed — used to be simply absent,
so `open_to_everyone` found nothing configured and the panel served every read endpoint with
`BEEVERFORGE_PANEL_TOKEN` set. A refusal is not "nothing is configured": it is a credential this
deployment did configure and nobody can check against. So the provider is misconfigured
(`misconfiguration`, refused when it is built, which the panel answers 503 by name), and on its own
it opens nothing and resolves nobody — not even a token the store did hand over, because the
operator meant the refused one to be the way in and an answer without it would be a guess.

AND SO DOES A LOGIN WITHHELD UNDER OPENFACTORY 0.7'S NAME (#739). `former_names.carry_over` never
reads `OPENFACTORY_PANEL_TOKEN` and the rest of `CLOSING_ENVS`' 0.7 names, because another
install's logins must never become this deployment's. Withheld and counted as nothing, the one
0.7 login of a deployment upgraded in place would have opened its panel to everyone. So a withheld
login whose `BEEVERFORGE_*` name is not set counts as configured and unusable, as a refused one
does: the provider is misconfigured, names the old and the new name (never a value), opens nothing
and resolves nobody until the deployment sets its own.
"""

from __future__ import annotations

import hmac
import logging
import time
from collections.abc import Collection, Mapping

from beeverforge import former_names
from beeverforge.approvals import _password_matches, hash_password
from beeverforge.identity.base import (
    LOGIN_PATH,
    PROJECT_GROUP_PREFIX,
    SATISFIED,
    UNKNOWN,
    StepUp,
    Subject,
    refused,
)
from beeverforge.login_names import (
    BOARD_PEOPLE_ENV,
    BOARD_SHARED_ENV,
    CLOSING_ENVS,
    PEOPLE_ENV,
    PRODUCER_PEOPLE_ENV,
    PRODUCT_PEOPLE_ENV,
    PRODUCT_SHARED_ENV,
    SHARED_ENV,
)
from beeverforge.policy.vocabulary import (
    ADMIN,
    FLOOR,
    OPERATOR,
    PRODUCER,
    PRODUCT,
    REQUESTER,
    roles_from_group,
)

log = logging.getLogger("beeverforge.identity")

#: THE NAMES OF THE VARIABLES THAT CLOSE THE DOOR live in `login_names`, a leaf that imports
#: nothing, because `former_names` withholds each under its 0.7 name and must not load this
#: package to learn them (#739). What each one is:
#:
#: - `PEOPLE_ENV`: `token:id:display` rows, comma-separated. The display name is optional.
#: - `SHARED_ENV`: the one shared password those rows replace. Still honoured; see the module
#:   docstring.
#: - `PRODUCT_PEOPLE_ENV`, `PRODUCT_SHARED_ENV`: THE SAME TWO SHAPES, FOR A CREDENTIAL THAT IS NOT
#:   AN OPERATOR'S (#98). A business analyst who writes requirements is not running the floor, and
#:   until these existed the only way to let them near the product role was to hand over the panel
#:   token — which also hands over merge and skip. A subject resolved from one of these carries the
#:   `product` group, and the action layer turns that into `Actor.scopes`; every row outside that
#:   area is then refused by name.
#: - `BOARD_PEOPLE_ENV`, `BOARD_SHARED_ENV`: THE SAME TWO SHAPES, FOR A CREDENTIAL TO THE BOARD AND
#:   NOTHING ELSE (#562). The panel token is everything, the product owner's area included — its
#:   documents, its attachments, the chat — and the only credential limited to the floor came from
#:   an identity provider's group. Whoever runs the board is not the product owner, and a
#:   credential that says so is issued here and by `beeverforge people invite --board`. It asserts
#:   the floor's group, so the gate refuses it the product area by name, exactly as a product
#:   credential is refused the floor. The panel token is unchanged: it stays the administrator's.
#: - `CLOSING_ENVS`: EVERY VARIABLE THAT CLOSES THE DOOR — the credentials this provider issues.
#:   One tuple, read by `open_to_everyone`, by the readiness report and by
#:   `former_names.NEVER_CARRIED`, so a variable added there closes all three.

#: The group name a product credential asserts. One string, defined once, because the identity
#: provider and the action layer have to agree on it and a typo would silently scope somebody to
#: an area that does not exist.
PRODUCT_GROUP = PRODUCT

#: The group a board credential asserts (see `BOARD_PEOPLE_ENV` above).
BOARD_GROUP = FLOOR


class LocalIdentity:
    """Credentials this deployment configured for itself, with no provider anywhere."""

    def __init__(self, *, env: dict[str, str] | None = None, store=None, now=None) -> None:
        self._now = now or time.time
        #: Read at construction, not per call: a provider whose answers change between two
        #: requests of the same session is a provider that can grant and revoke silently.
        #:
        #: THE DEPLOYMENT'S OWN ARE READ THROUGH THE CREDENTIAL STORE (#742) — every variable that
        #: closes the door, and nothing else of the environment, which this provider never read.
        #:
        #: AND WHICH OF THEM ITS STORE REFUSES, `{name: why}`, read at the same moment: a refused
        #: closing variable keeps the door shut and admits nobody (see the module docstring).
        self._refused: dict[str, str] = {}
        #: AND WHICH LOGINS THIS PROCESS WITHHELD UNDER OPENFACTORY 0.7'S NAMES (#739), `{old:
        #: new}`, each whose new name is not set: carried, it would have closed the door, so it
        #: joins `_refused` and closes it here too, admitting nobody, exactly as a refused one does.
        self._withheld: dict[str, str] = {}
        if env is None:
            from beeverforge.adapters.credential_store.registry import held, refusals

            env = held(CLOSING_ENVS)
            self._refused = refusals(CLOSING_ENVS)
            self._withheld = withheld_logins(env)
            self._refused.update(dict.fromkeys(self._withheld, "withheld under its 0.7 name"))
        self._env = dict(env)
        #: The people registered by invitation (`people.py`), opened on first use: most calls
        #: are answered by the environment map and never read the store.
        self._store = store
        #: Why the store could not be read, once it could not — kept for this provider's life,
        #: which is one request: its answers then agree with each other (the reason `_env` is
        #: read once, above), and a store that times out costs the request one timeout, not one
        #: per question.
        self._unreadable = ""

    def step_up(self, subject: Subject, *, within: int, proof: str = "") -> StepUp:
        """Ask the person for their password again, against the people store.

        `proof` is the password. NO SIDE EFFECT (no session is opened), so asking twice is safe.
        An unknown person and a wrong password get the same answer and cost the same time. The
        password is compared by the store's own salted comparison and is never logged. NEVER
        RAISES: a store that cannot answer is a refusal, not an approval."""
        try:
            person = self.people().snapshot().people.get(str(subject.id or "").strip())
            attempt = str(proof or "")
            if person is None or not person.password_hash or not attempt:
                hash_password("x")  # burn the time a real check would, so these are not told apart
                return refused("the password was not accepted", within=within)
            if not _password_matches(attempt, person.password_hash):
                return refused("the password was not accepted", within=within)
            return StepUp(SATISFIED, "", int(self._now()), within)
        except Exception as exc:
            log.warning("the local identity provider could not re-check a person (%s)",
                        type(exc).__name__)
            return refused("the people store could not be read, so the password was not checked",
                           within=within)

    def has_password(self, subject: Subject) -> bool:
        """Whether `subject` has a password of their own that `step_up` can check: a person
        registered by invitation, who chose one. A person signed in with a token row of the
        deployment's own configuration has none, so no step-up of theirs can pass, and whoever
        refuses one names what they can do instead. NOT PART OF THE PORT: asked by `getattr`.

        True when the store cannot be read: that is not "has none", and `step_up`'s own refusal
        already says the store could not be read. NEVER RAISES."""
        try:
            person = self.people().snapshot().people.get(str(subject.id or "").strip())
        except Exception as exc:
            log.warning("the local identity provider could not read the people store (%s)",
                        type(exc).__name__)
            return True
        return person is not None and bool(person.password_hash)

    def people(self):
        """The registered-people store this provider answers from."""
        if self._store is None:
            from beeverforge.identity.people import PeopleStore

            self._store = PeopleStore()
        return self._store

    def _readable(self):
        """`people()`, for this row's OWN questions — raising at once when an earlier question
        of this provider already found the store unreadable."""
        if self._unreadable:
            from beeverforge.observability.query import StoreUnreadable

            raise StoreUnreadable(self._unreadable)
        return self.people()

    def _could_not_read(self, exc: Exception) -> None:
        self._unreadable = str(exc).strip() or "the people store could not be read"

    def misconfiguration(self) -> str:
        """One sentence naming the closing variables the credential store refuses, and the logins
        this process withheld under their 0.7 names with the names to set instead — or `""`. The
        registry refuses a provider that answers this (`identity.registry`), as it refuses an
        `oidc` row with no issuer, so the panel answers "cannot check" to everybody.

        NAMES ONLY, NOT THE STORE'S REASONS: the login route answers a caller nobody identified
        with this sentence, and a reason names a path. Each reason is in the log already — the
        store says every refusal as it reads — and `beeverforge doctor` says it with its repair."""
        store = sorted(set(self._refused) - set(self._withheld))
        return "; and ".join(filter(None, (_refusal_sentence(store),
                                           _withheld_sentence(self._withheld))))

    def unavailable(self) -> str:
        """`""`, or one sentence: an answer this provider gave was given WITHOUT the people store,
        because it could not be read. NOT PART OF THE PORT — a door asks by `getattr` and takes
        only a non-empty `str`, so a row that never heard of this keeps working. A row with a
        store of its own declares the same thing the same way."""
        return self._unreadable

    @property
    def login_path(self) -> str:
        """Where the panel sends a browser with no credential — the login form, once anybody is
        registered by invitation; `""` before that, so a token deployment keeps its prompt and no
        door is drawn where there is none. `""` too while the store cannot be read: the form
        could not sign anybody in, and `unavailable()` says why."""
        from beeverforge.observability.query import StoreUnreadable

        try:
            return LOGIN_PATH if self._readable().has_people() else ""
        except StoreUnreadable as exc:
            self._could_not_read(exc)
            return ""

    def _board_token_deprecated(self) -> None:
        log.warning("BEEVERFORGE_BOARD_TOKEN_DEPRECATED a board token was presented; grant "
                    "`operator` through a project's `admins`, BEEVERFORGE_OIDC_GROUPS or an "
                    "invitation instead — the board token variables are removed in a later release")

    def identify(self, *, credential: str, via: str = "") -> Subject | None:
        """Who holds this token, and what they are scoped to. None when nobody does.

        NARROW BEFORE BROAD. The product map is read first, so a token that a mistake put in BOTH
        resolves to the SMALLER authority. Getting this backwards would mean a copy-paste could
        silently widen a business analyst's credential into an operator's, and the direction a
        configuration error fails in is the only thing that makes it survivable.

        AND EVERY SCOPED CREDENTIAL BEFORE ANY UNSCOPED ONE (#562): the product's rows and shared
        token, then the board's, then the panel's. A secret in a panel row and a scoped shared
        token was the administrator's while the shared tokens came after the panel's rows; now it
        is the scoped one, as a secret in a product and a board variable is the product's."""
        try:
            token = str(credential or "").strip()
            if not token or self._refused:
                return None
            for person in _people(self._env.get(PRODUCER_PEOPLE_ENV, "")):
                if hmac.compare_digest(token, person.token):
                    # NO GROUP: `product` would grant `requester`, and a producer holds one role
                    return Subject(id=person.id, display=person.display or person.id,
                                   via="local", roles=(PRODUCER,))
            for person in _people(self._env.get(PRODUCT_PEOPLE_ENV, "")):
                if hmac.compare_digest(token, person.token):
                    return Subject(id=person.id, display=person.display or person.id,
                                   via="local", groups=(PRODUCT_GROUP,), roles=(REQUESTER,))
            product_shared = str(self._env.get(PRODUCT_SHARED_ENV, "") or "")
            if product_shared and hmac.compare_digest(token, product_shared):
                log.info("BEEVERFORGE_IDENTITY_ANONYMOUS a caller presented the shared PRODUCT "
                         "token; "
                         "set %s to record who is acting", PRODUCT_PEOPLE_ENV)
                # Anonymous in the audit line, like its floor equivalent — but still SCOPED, which
                # is a different question from being named. Returning `UNKNOWN` here would hand a
                # product credential the floor.
                return Subject(id="", display="somebody with the product token",
                               via=UNKNOWN.via, groups=(PRODUCT_GROUP,), roles=(REQUESTER,))
            for person in _people(self._env.get(BOARD_PEOPLE_ENV, "")):
                if hmac.compare_digest(token, person.token):
                    self._board_token_deprecated()
                    return Subject(id=person.id, display=person.display or person.id,
                                   via="local", groups=(BOARD_GROUP,), roles=(OPERATOR,))
            board_shared = str(self._env.get(BOARD_SHARED_ENV, "") or "")
            if board_shared and hmac.compare_digest(token, board_shared):
                self._board_token_deprecated()
                log.info("BEEVERFORGE_IDENTITY_ANONYMOUS a caller presented the shared BOARD "
                         "token; set %s to record who is acting", BOARD_PEOPLE_ENV)
                # anonymous in the audit line and still SCOPED, as the product token above
                return Subject(id="", display="somebody with the board token",
                               via=UNKNOWN.via, groups=(BOARD_GROUP,), roles=(OPERATOR,))
            for person in _people(self._env.get(PEOPLE_ENV, "")):
                # CONSTANT TIME, because this compares a secret. `==` on a token leaks its prefix
                # to anyone who can measure, and the panel is reachable from a browser.
                if hmac.compare_digest(token, person.token):
                    return Subject(id=person.id, display=person.display or person.id, via="local",
                                   roles=(ADMIN,))
            registered = self._session_of(token)
            if registered is not None:
                # A SESSION OF A PERSON REGISTERED BY INVITATION (#33): named, and scoped to the
                # groups the invitation carried — a product invitation is a product credential.
                groups = tuple(registered.groups)
                roles: tuple[str, ...] = ()
                for group in groups:
                    roles += roles_from_group(group)
                # a confinement says where and not what: with no other group the person holds
                # what an invitation with none gives. A group nobody knows gives nothing
                if all(group.startswith(PROJECT_GROUP_PREFIX) for group in groups):
                    roles = (ADMIN,)
                return Subject(id=registered.id, display=registered.display or registered.id,
                               via="local", groups=groups, roles=tuple(dict.fromkeys(roles)))
            shared = str(self._env.get(SHARED_ENV, "") or "")
            if shared and hmac.compare_digest(token, shared):
                # THE AUDIT GAP, SAID OUT LOUD ONCE PER USE. This is the state the card calls "a
                # shared password, not an identity", and it stays reachable on purpose — the fix
                # for it is configuration, and locking a deployment out is not a fix.
                log.info("BEEVERFORGE_IDENTITY_ANONYMOUS a caller presented the shared "
                         "panel token; "
                         ""
                         ""
                         "set %s to record who is acting", PEOPLE_ENV)
                return Subject(id="", display=UNKNOWN.display, via=UNKNOWN.via, roles=(ADMIN,))
            return None
        except Exception as exc:  # noqa: BLE001 — an identity provider never takes the door down
            log.warning("the local identity provider could not read a credential (%s)", exc)
            return None

    def _session_of(self, token: str):
        """The registered person holding this session, or None — and None with `unavailable()`
        set when the store could not be read: the credential was NOT found wanting, it could not
        be looked up, and the shared rows below it are still consulted because they need no
        store."""
        from beeverforge.observability.query import StoreUnreadable

        try:
            return self._readable().session_of(token)
        except StoreUnreadable as exc:
            self._could_not_read(exc)
            return None

    def open_to_everyone(self) -> bool:
        """Whether this deployment configured NO credential at all.

        A SEPARATE QUESTION FROM `identify`, and it has to be, because the two answers point
        opposite ways: with nothing configured every request is unauthenticated *and permitted*
        (the local-development default this platform has always had), while with something
        configured an unresolvable credential must be refused. Folding them together is how "unset
        means open" becomes "unknown means open".

        THE PRODUCT VARIABLES COUNT AS CONFIGURATION. They have to: a deployment that issued only
        product credentials — the exact shape of "a BA needs to write requirements and nobody else
        needs the panel yet" — would otherwise answer "nothing is configured" and serve every read
        endpoint to the internet unauthenticated, which is the one direction this gate must never
        fail in and the direction it already failed in once (C-26).

        A REFUSED ONE COUNTS TOO (review of #822): what the store would not hand over is still
        what the operator configured, and "I could not read it" is not "it is not there"."""
        if self._refused:
            log.error("BEEVERFORGE_IDENTITY_REFUSED the panel stays closed: %s",
                      self.misconfiguration())
            return False
        if closes_the_door(self._env, withheld=self._withheld):
            return False
        # A REGISTERED PERSON CLOSES THE DOOR TOO (#33) — and only a registered one: an invitation
        # nobody has redeemed yet must not lock the operator out of an open panel before the first
        # person can get in.
        #
        # AND A STORE THAT CANNOT BE READ CLOSES IT. "Nobody is registered" opens this door, so it
        # has to be an ANSWER the store gave: the store used to hand back an empty snapshot when
        # it could not be read, and this line read that as a new install. A store that answers
        # and is empty — a new install — is still open, and so is a deployment that declared no
        # store at all (the `null` sink reads as `[]`, honestly: nothing was ever kept there).
        from beeverforge.observability.query import StoreUnreadable

        try:
            return not self._readable().has_people()
        except StoreUnreadable as exc:
            self._could_not_read(exc)
            return False


def closes_the_door(held: Mapping[str, object], *, refused: Collection[str] = (),
                    withheld: Mapping[str, str] | None = None) -> bool:
    """Whether the closing variables close the panel: one that `held` sets, one the store
    `refused`, or a login this process withheld under its 0.7 name whose new name `held` does
    not answer (`withheld`, asked of `former_names` when not given) — configured, and unusable.

    THE ONE RULE, asked by the panel (`open_to_everyone`), by the readiness report and by the
    revocation of the last person, so the three never disagree about whether the panel is open
    (#739): a copy that forgot the withheld logins called a closed panel open to everyone."""
    withheld = withheld_logins(held) if withheld is None else withheld
    if refused or withheld:
        return True
    return any(_is_set(held, name) for name in CLOSING_ENVS)


def withheld_logins(held: Mapping[str, object]) -> dict[str, str]:
    """`{old: new}` for each login this process withheld under its OpenFactory 0.7 name
    (`former_names.withheld()`) whose `BEEVERFORGE_*` name `held` does not answer — names only.
    One whose new name is set was never going to be read, carried or not, and closes nothing.
    A BLANK VALUE IS NOT SET (the compose file's empty row): it cancels no withheld login, by the
    rule the door reads every closing variable with (`_is_set`)."""
    renamed = {old: former_names.PREFIX + old[len(former_names.FORMER_PREFIX):]
               for old in former_names.withheld()}
    return {old: new for old, new in renamed.items() if not _is_set(held, new)}


def _is_set(held: Mapping[str, object], name: str) -> bool:
    """Whether `held` sets `name` to a value: a blank or whitespace-only one is not set."""
    return bool(str(held.get(name, "") or "").strip())


def _refusal_sentence(refused: list[str]) -> str:
    """The misconfiguration's part for the closing variables the store refuses; "" for none."""
    if not refused:
        return ""
    return (f"the credential store refuses {', '.join(refused)}, which this deployment configured "
            f"to close the panel, so nobody can be checked and nobody is let in — `beeverforge "
            f"doctor` says why, and the panel's log names each refusal")


def _withheld_sentence(withheld: dict[str, str]) -> str:
    """The misconfiguration's part for the withheld logins: what was not read and what to set;
    "" for none."""
    if not withheld:
        return ""
    return (f"this process did not read {', '.join(sorted(withheld))}, OpenFactory 0.7's names "
            f"for logins that close the panel, so nobody is let in until "
            f"{', '.join(withheld[old] for old in sorted(withheld))} "
            f"{'is' if len(withheld) == 1 else 'are'} set to this deployment's own — "
            f"`beeverforge doctor` lists each")


class _Person:
    __slots__ = ("token", "id", "display")

    def __init__(self, token: str, ident: str, display: str) -> None:
        self.token, self.id, self.display = token, ident, display


def _people(raw: str) -> list[_Person]:
    """`token:id:display` rows → people. A malformed row is SKIPPED AND LOGGED, never guessed at:
    a half-parsed row would hand somebody an identity that is not theirs."""
    out: list[_Person] = []
    for row in str(raw or "").split(","):
        row = row.strip()
        if not row:
            continue
        parts = [p.strip() for p in row.split(":")]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            log.warning("BEEVERFORGE_IDENTITY_BAD_ROW ignoring a %s entry that is not "
                        "'token:id[:display]' — that person cannot be identified", PEOPLE_ENV)
            continue
        out.append(_Person(parts[0], parts[1], ":".join(parts[2:]).strip()))
    return out
