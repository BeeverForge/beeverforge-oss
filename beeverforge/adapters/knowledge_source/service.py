"""The `beeverforge-knowledge` row: BeeverForge Knowledge, an optional separate service, searched
over HTTP as the product owner role its administrator registered for this product (ADR-0052 D15).

WHAT IT SENDS. `POST <BEEVERFORGE_KNOWLEDGE_URL>/api/search/stream` with the query, the product to
search within, and the places to leave out (`EXCLUDING_FIELD`): the product's context repository
and its board, whose documents the role's own search already reads. It authenticates with the
bearer token of the role registered for THIS product — `product.knowledge.token_env` in the
registry names where it is — so the role reads what that registration lets it read, and nothing
else, and names no person unless the product's binding asks for it (`product.knowledge.
names_person`, #916): then the turn's subject is sent as `PERSON_HEADER`. Who may talk to the role
is the deployment's to decide (docs/configuration.md).

ONE TOKEN PER PRODUCT, NEVER ONE FOR THE DEPLOYMENT. A deployment serves many products, and a role
shared by two would read one product for the other. So there is no deployment-wide token: a
product that names none is not searched, and a name another product names too is refused — each
said in one line of the facts, and the other product named in the platform's log alone.

THE TOKEN IS A CREDENTIAL, AND IS TREATED AS ONE. It is read through the credential store when the
row searches (`adapters/credential_store/registry.py`), so a store that rotates it is read again
and a mounted secret file works as a variable does. It is held nowhere between searches, sent to
the one address the deployment configured and to no address a redirect names (redirects are not
followed), sent in clear to no host but this machine's loopback, and never written: not in a log
line, not in a refusal, not in the pack. The worktree box strips every product's token variable
from what a workload can read (`token_variables`).

WHAT IT READS BACK, AS IT COMES. The service pushes its search as server-sent events: `hits`, what
the words as written found, at once; then, when its account searches across languages, `across`,
the whole result with the words in its other languages too. Each is yielded as it arrives, and the
core keeps the last it was handed within its bound. A stream larger than `MAX_STREAM_BYTES`, or an
event of another shape, is not a search. A 429 whose `Retry-After` is at most
`SHORT_WAIT_SECONDS` is waited for and asked again ONCE — never in a loop: the turn waits for this,
and a rate-limited service asked again and again is the load that limited it.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import math
import os
import re
import ssl
import threading
import time
import uuid
from collections.abc import Iterator
from urllib.parse import urlsplit

import httpx

from beeverforge.adapters.credential_store import registry as credential_store
from beeverforge.adapters.knowledge_source import registry
from beeverforge.adapters.knowledge_source.base import (
    Elsewhere,
    Found,
    NotAsked,
    Passage,
    Place,
    Unreachable,
)

log = logging.getLogger("beeverforge.knowledge_source")

URL_ENV = "BEEVERFORGE_KNOWLEDGE_URL"
#: A PEM file of CA certificates trusted for the service's address alone, after the process's own
#: roots. Only this row's client is handed the context it builds: the forge, the tracker and every
#: other client of the process keep their trust store.
CA_FILE_ENV = "BEEVERFORGE_KNOWLEDGE_CA_FILE"
#: A CA file may be at most this many bytes: a certificate bundle is kilobytes, and a larger file
#: is refused after reading one byte more, rather than read into a worker's memory.
MAX_CA_FILE_BYTES = 1_048_576
#: A PEM private key block, in any of its names (RSA, EC, OPENSSH, PKCS#8, encrypted).
_PRIVATE_KEY_PEM = re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----", re.IGNORECASE)

#: The service's search door, as it is found (its stream).
SEARCH_PATH = "/api/search/stream"
#: THE REQUEST'S NAME FOR THE PLACES TO LEAVE OUT, as the service spells it, each place
#: `{"kind", "container"}` (`_place`). One name here, so a change of the service's spelling is a
#: change of this line.
EXCLUDING_FIELD = "excluding"
#: The service's events: what the words as written found, and the whole of it across languages.
HITS, ACROSS, LICENCE_ENDED = "hits", "across", "licence.ended"
#: The longest query the service takes; a longer one is cut, never refused.
MAX_QUERY_CHARS = 4000
#: A search is a few dozen passages, twice; anything larger is not one.
MAX_STREAM_BYTES = 4_000_000
#: How many of a search's hits are read, and how many of the languages it says it is still
#: searching: the core hands eight passages, and a stream of thousands of small hits, or of a
#: language list the size of the stream, is read no further than this.
MAX_HITS = 64
MAX_PENDING = 8
#: How much of a refusal's body is read for its reason.
REFUSAL_BYTES = 4096
#: A `Retry-After` at most this long is waited for, once.
SHORT_WAIT_SECONDS = 2.0
#: Hosts a token may be sent to over plain http: this machine's own.
_LOOPBACK_NAMES = frozenset({"localhost"})

#: THE HEADER THAT NAMES THE PERSON ASKING (#916): their id at the service, or their subject at the
#: identity provider. Sent only when the turn names one, and only to `URL_ENV`'s address.
PERSON_HEADER = "Knowledge-Person"
#: The longest person a header carries; a longer one is no subject, and is named to nobody.
MAX_PERSON_CHARS = 256

NAME = "BeeverForge Knowledge"


def _loopback(host: str) -> bool:
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _address(said: str) -> str:
    """The service's base address, or `NotAsked` naming the variable: https, or http to this
    machine's loopback alone — a bearer token sent in clear across a network is a token handed to
    whoever is on it. No userinfo, query or fragment: the address names a place, not a secret."""
    if not said:
        raise NotAsked(f"{URL_ENV} is not set: it names where {NAME} is")
    parts = urlsplit(said)
    host = parts.hostname or ""
    if parts.scheme not in ("https", "http") or not host:
        raise NotAsked(f"{URL_ENV} is not an http(s) address")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise NotAsked(f"{URL_ENV} carries more than a place (userinfo, a query or a fragment)")
    if parts.scheme == "http" and not _loopback(host):
        raise NotAsked(f"{URL_ENV} is plain http to another machine, and the token would cross the "
                       f"network in clear: give its https address")
    return said.rstrip("/")


def _ca_file_named() -> str:
    """The CA file the deployment named, stripped, or "" when unset."""
    return (os.environ.get(CA_FILE_ENV) or "").strip()


def _verify() -> ssl.SSLContext | None:
    """The trust store for this row's client: the process's own roots and, when `CA_FILE_ENV`
    names a PEM file, the CA certificates that file holds — for Knowledge's address alone, because
    only this row's client is handed the context. None when unset: the row trusts what it does
    today.

    The file is read and checked when the row is built: a missing or unreadable file, one holding
    no certificate, or one holding a private key is `NotAsked`, naming the setting and never a
    byte of the file."""
    named = _ca_file_named()
    if not named:
        return None
    try:
        with open(named, "rb") as handle:
            pem = handle.read(MAX_CA_FILE_BYTES + 1)
    except OSError as exc:
        raise NotAsked(f"{CA_FILE_ENV} names a file that cannot be read "
                       f"({type(exc).__name__}): give a PEM file of CA certificates") from None
    if len(pem) > MAX_CA_FILE_BYTES:
        raise NotAsked(f"{CA_FILE_ENV} names a file larger than {MAX_CA_FILE_BYTES} bytes: give "
                       f"a PEM file of CA certificates") from None
    if _PRIVATE_KEY_PEM.search(pem):
        raise NotAsked(f"{CA_FILE_ENV} holds a private key: give a PEM file of CA certificates, "
                       f"never a private key") from None
    context = httpx.create_ssl_context(verify=True)
    try:
        context.load_verify_locations(cadata=pem.decode("ascii"))
    except (ssl.SSLError, UnicodeDecodeError, ValueError):
        raise NotAsked(f"{CA_FILE_ENV} holds no certificate: give a PEM file of CA certificates"
                       ) from None
    return context


def _variable(reference: str) -> tuple[str, str]:
    """A token reference as the variable it names: `env:X` and a bare `X` are one variable."""
    store, name = credential_store.parse(reference)
    return ("" if store == "env" else store, name)


def _the_secret(reference: str) -> tuple[str, str]:
    """Which secret `reference` reads: the reference that answers for it now (`file:x`, `env:X`),
    so `X` and `file:X` under a file store are one secret — or, when nothing answers, its
    spelling, so two references to nothing are told apart by what they name."""
    answering = credential_store.source(reference)
    return ("answers", answering) if answering else _variable(reference)


def token_variables() -> frozenset[str] | None:
    """The NAMES of the variables the registry's entries say hold their products' roles' tokens — a
    bare name or an `env:` reference; a reference to another store names no variable — or None
    when the registry cannot be read at all. What a box withholds from its workload
    (`withheld_from`): a workload of one product holding another's token could read that product
    as its role.

    EVERY ENTRY, AS WRITTEN. An entry that does not build still names its token: read through the
    built projects, a typo elsewhere in it handed its token to every workload (review of #661)."""
    from beeverforge.registry import ProjectRegistry

    try:
        entries = ProjectRegistry().entries_as_written()
    except Exception:  # noqa: BLE001 — said, and answered by withholding every name it could be
        log.warning("BEEVERFORGE_KNOWLEDGE_TOKENS_UNREAD the registry could not be read: every "
                    "variable a product's knowledge token could be is withheld from workloads",
                    exc_info=True)
        return None
    named = (_variable(_token_env_written(entry)) for entry in entries.values())
    return frozenset(name for store, name in named if name and not store)


def _token_env_written(entry: dict) -> str:
    """`product.knowledge.token_env` as an entry writes it, "" when it writes none."""
    product = entry.get("product")
    knowledge = product.get("knowledge") if isinstance(product, dict) else None
    named = knowledge.get("token_env") if isinstance(knowledge, dict) else None
    return named.strip() if isinstance(named, str) else ""


def could_name_a_token(name: str) -> bool:
    """Whether a `knowledge:` block could name the variable `name`, when no registry says which:
    one shaped like a credential (`environ.holds_a_credential`), or one that names the source."""
    from beeverforge.environ import holds_a_credential

    return holds_a_credential(name.upper()) or "KNOWLEDGE" in name.upper()


def withheld_from(names, *, spare=(), declared=()) -> frozenset[str]:
    """Which of the variable `names` a box withholds as a product's knowledge token: every one the
    registry's entries name — and, when the registry cannot be read, FAILING CLOSED, every one a
    `knowledge:` block could name (`could_name_a_token`), but:

    - `spare`, the harness's own login, which no knowledge token is and without which nothing in
      the box runs;
    - a name `box.env` DECLARES (`declared`) that does not name the source: the operator handed it
      to the box by name — `NPM_TOKEN` for a build — and the box gets exactly what it declared. A
      declared name with `KNOWLEDGE` in it is still withheld. The one it cannot tell apart is a
      knowledge token the operator named otherwise AND listed in `box.env` itself, on a registry
      nobody can read: that is the trade, and docs/configuration.md says it."""
    named = token_variables()
    if named is not None:
        return frozenset(named)
    spared, handed = set(spare), set(declared)
    return frozenset(name for name in names if name not in spared and (
        "KNOWLEDGE" in name.upper() if name in handed else could_name_a_token(name)))


def _shared_with(project, token_env: str) -> str:
    """The registry name of an entry of ANOTHER product that names the same token, or "" — every
    entry as written, built or not, so a typo elsewhere in an entry never hides that it shares the
    token; `NotAsked` when the registry cannot be read, since then nobody can say it does not."""
    from types import SimpleNamespace

    from beeverforge.product.key import product_key
    from beeverforge.registry import ProjectRegistry

    mine = _the_secret(token_env)
    try:
        own = product_key(project)
        entries = ProjectRegistry().entries_as_written()
    except Exception:  # noqa: BLE001 — said, and answered by asking nothing
        log.warning("BEEVERFORGE_KNOWLEDGE_TOKENS_UNREAD the registry could not be read: whether "
                    "another product names this product's token is unknown", exc_info=True)
        raise NotAsked("the registry could not be read, so whether another product names the same "
                       "token is unknown") from None
    for name, entry in entries.items():
        theirs = _token_env_written(entry)
        product = entry.get("product") if isinstance(entry.get("product"), dict) else {}
        other = SimpleNamespace(name=str(entry.get("name") or name), product=SimpleNamespace(
            docs_repo=str(product.get("docs_repo") or "")) if product else None)
        if theirs and _the_secret(theirs) == mine and product_key(other) != own:
            return name
    return ""


def _the_token(token_env: str) -> str:
    """The token, read through the store now; `NotAsked` naming the reference when nothing holds it
    or the store refuses it — never the value, never in a log line."""
    found = credential_store.look(token_env)
    if found.refused:
        raise NotAsked(f"the credential store refused {token_env}: {found.refused}")
    if not found.value or not found.value.strip():
        raise NotAsked(f"{token_env} holds no token: it is the token of the role {NAME}'s "
                       f"administrator registered for this product")
    return found.value.strip()


class KnowledgeService:
    """The row. Holds where the service is, where this product's token is, and the bound — never
    the token."""

    display_name = NAME

    def __init__(self, *, url: str, token_env: str,
                 timeout: float = registry.DEFAULT_BOUND_SECONDS,
                 transport: httpx.BaseTransport | None = None,
                 verify: ssl.SSLContext | None = None) -> None:
        self.url = url
        self.token_env = token_env
        self.timeout = timeout
        self._transport = transport
        self._verify = verify

    def __repr__(self) -> str:
        return f"KnowledgeService(url={self.url!r})"

    @classmethod
    def configured(cls, project=None) -> KnowledgeService:
        """The row as the deployment and this product configured it, or `NotAsked` naming what is
        missing. The token is not read here: it is read at each search, before anything is sent."""
        url = _address((os.environ.get(URL_ENV) or "").strip())
        verify = _verify()
        token_env = registry.token_env_of(project)
        if not token_env:
            raise NotAsked(f"this product names no `product.knowledge.token_env` in the registry: "
                           f"the variable holding the token of the role {NAME}'s administrator "
                           f"registered for it")
        if other := _shared_with(project, token_env):
            log.warning("BEEVERFORGE_KNOWLEDGE_TOKEN_SHARED project=%s other=%s — each product's "
                        "role has its own token", getattr(project, "name", "?"), other)
            raise NotAsked("the token this product names is named by another product too (the "
                           "platform's log says which): each product's role has its own token")
        return cls(url=url, token_env=token_env, timeout=registry.bound(), verify=verify)

    def search(self, query: str, *, product: str = "", excluding: tuple[Place, ...] = (),
               stop: threading.Event | None = None, person: str = "") -> Iterator[Found]:
        """What the service finds, as it finds it. `stop`, once set, ends the read at the next
        thing the stream sends and closes the connection: a turn that stopped waiting at its bound
        leaves no reader behind it, however long the service keeps the stream open.

        `person`, when there is one, is sent as `PERSON_HEADER` to this service's address and to
        no other (redirects are not followed). It is the deployment's subject: it is in no log
        line and no sentence of this module, and never in the body."""
        body = _request(query, product, excluding)
        named = _person_header(person)
        for attempt in (1, 2):
            try:
                with httpx.Client(timeout=self.timeout, follow_redirects=False,
                                  transport=self._transport,
                                  verify=self._verify if self._verify is not None else True
                                  ) as client:
                    with client.stream(
                            "POST", f"{self.url}{SEARCH_PATH}", content=json.dumps(body),
                            headers={"Authorization": f"Bearer {_the_token(self.token_env)}",
                                     "Content-Type": "application/json",
                                     "Accept": "text/event-stream", **named}) as response:
                        if response.status_code == 429 and attempt == 1:
                            wait = _retry_after(response.headers.get("retry-after"))
                            if wait is None or wait > SHORT_WAIT_SECONDS:
                                raise NotAsked("it asked to be asked again later (HTTP 429)")
                        elif response.status_code == 429:
                            raise NotAsked("it asked to be asked again later (HTTP 429), twice")
                        else:
                            yield from _events(query, response, stop=stop)
                            return
            except httpx.TimeoutException:
                raise Unreachable(f"it did not answer within {self.timeout:g} seconds") from None
            except httpx.ConnectError as exc:
                # THE CLASS, NEVER THE MESSAGE: an error's words can carry the request it failed on
                log.warning("BEEVERFORGE_KNOWLEDGE_SOURCE_UNREACHABLE %s", type(exc).__name__)
                raise Unreachable(f"it could not be reached at its address "
                                  f"({type(exc).__name__})") from None
            except httpx.HTTPError as exc:
                log.warning("BEEVERFORGE_KNOWLEDGE_SOURCE_FAILED %s", type(exc).__name__)
                raise NotAsked(f"the connection to it failed ({type(exc).__name__})") from None
            time.sleep(wait)


def _person_header(person: str) -> dict[str, str]:
    """`{PERSON_HEADER: person}` for a person that is one line of printable ASCII within
    `MAX_PERSON_CHARS`, else `{}`: a subject is an id or an address, and a value that could end the
    header line, or that no header carries, is named to nobody. The search then goes out UNNAMED,
    and one log line says so — by its reason, never by the value, which is the deployment's."""
    said = str(person or "").strip()
    if not said:
        return {}
    if len(said) > MAX_PERSON_CHARS:
        reason = "too_long"
    elif not said.isascii() or not said.isprintable():
        reason = "not_printable_ascii"
    else:
        return {PERSON_HEADER: said}
    log.warning("BEEVERFORGE_KNOWLEDGE_PERSON_NOT_SENT reason=%s — searched without naming the "
                "person", reason)
    return {}


def _request(query: str, product: str, excluding: tuple[Place, ...]) -> dict:
    """The search's body: the query, the product when there is one, the places to leave out."""
    if len(query) > MAX_QUERY_CHARS:
        log.warning("a question of %d characters is sent cut to its first %d (MAX_QUERY_CHARS)",
                    len(query), MAX_QUERY_CHARS)
    body: dict[str, object] = {"query": query[:MAX_QUERY_CHARS]}
    if product:
        body["product"] = product
    if excluding:
        body[EXCLUDING_FIELD] = [_place(place) for place in excluding]
    return body


def _place(place: Place) -> dict[str, str]:
    """A place as the service's `excluding` names one."""
    return {"kind": place.kind, "container": place.container}


def _retry_after(said: str | None) -> float | None:
    """Seconds to wait, from a `Retry-After` of seconds; None for a date or anything else, which is
    read as "later" and not waited for."""
    try:
        seconds = float(said or "")
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


#: What each refusal is said as. Anything else that is not 200 is "answered HTTP <n>".
_REFUSALS = {
    401: "refused the token this product names (HTTP 401)",
    # THE SERVICE ANSWERS 403 FOR TWO THINGS: a token it will not take, and every door once its
    # licence's term has ended (its body's `reason` says which, `_refused`)
    403: "refused (HTTP 403: the token this product names, or the service's licence has ended)",
}
#: The reason the service's 403 gives when its licence's term has ended.
LICENCE_ENDED_REASON = "licence_ended"
#: The reason the service's 403 gives when the person a request names is not one it knows (#916).
PERSON_UNKNOWN_REASON = "person_unknown"  # the documented contract: docs/configuration.md


def _refused(response: httpx.Response) -> str:
    """Why the service did not search, in one sentence: its reason when its body says one we know,
    else the status's own words. The body is read no further than `REFUSAL_BYTES`."""
    if response.status_code == 403:
        read = b""
        try:
            for chunk in response.iter_bytes():
                read += chunk
                if len(read) >= REFUSAL_BYTES:
                    break
            reason = json.loads(read[:REFUSAL_BYTES]).get("reason")
        except (ValueError, AttributeError, httpx.HTTPError):
            reason = None
        if reason == LICENCE_ENDED_REASON:
            return "its licence term has ended (HTTP 403)"
        if reason == PERSON_UNKNOWN_REASON:
            # THE SENTENCE NAMES NO ONE: the subject is the deployment's, and the sentence is read
            # by the role and written to the manifest
            return "did not search: the person asking is not known there (HTTP 403)"
    return _REFUSALS.get(response.status_code, f"answered HTTP {response.status_code}")


def _events(query: str, response: httpx.Response, *,
            stop: threading.Event | None = None) -> Iterator[Found]:
    """Each search the stream says, as it says it; `NotAsked` for a refusal, for a stream that is
    not a search, and for one that said nothing. Ends quietly once `stop` is set."""
    if response.status_code != 200:
        raise NotAsked(f"it {_refused(response)}")
    said_any = False
    for event, data in _server_sent(response, stop=stop):
        if event == LICENCE_ENDED:
            if said_any:
                return
            raise NotAsked("its licence term has ended")
        if event not in (HITS, ACROSS):
            continue
        try:
            found = _found(query, json.loads(data), pending=event == HITS)
        except (ValueError, TypeError, KeyError, AttributeError):
            raise NotAsked("it sent back something that is not a search") from None
        said_any = True
        yield found
    if not said_any:
        raise NotAsked("it sent back no search")


def _server_sent(response: httpx.Response, *,
                 stop: threading.Event | None = None) -> Iterator[tuple[str, str]]:
    """`(event, data)` for each server-sent event, read within `MAX_STREAM_BYTES` — split by hand
    from the bytes, so one line without an end is bounded too — and no further once `stop` is
    set: a keepalive keeps a stream from ever going silent, so only this ends its reader."""
    read, buffer, event, data = 0, b"", "message", []
    for chunk in response.iter_bytes():
        if stop is not None and stop.is_set():
            return
        read += len(chunk)
        if read > MAX_STREAM_BYTES:
            raise NotAsked(f"it sent back more than a search is (over {MAX_STREAM_BYTES} bytes)")
        buffer += chunk
        *lines, buffer = buffer.split(b"\n")
        for raw in lines:
            line = raw.decode("utf-8", errors="replace").rstrip("\r")
            if not line:
                if data:
                    yield event, "\n".join(data)
                event, data = "message", []
            elif line.startswith(":"):
                continue
            else:
                field, _, value = line.partition(":")
                value = value[1:] if value.startswith(" ") else value
                if field == "event":
                    event = value
                elif field == "data":
                    data.append(value)
    if data:
        yield event, "\n".join(data)


def _found(query: str, body: dict, *, pending: bool) -> Found:
    """The search an event's `found` says, or a `TypeError`/`KeyError`/`ValueError` for one that
    is not. Unknown fields are ignored: the service may say more than the pack writes."""
    said = body["found"]
    if not isinstance(said, dict) or not isinstance(said["hits"], list):
        raise TypeError("not a search")
    read_as = said.get("read_as")
    excluded = said.get("excluded") if isinstance(said.get("excluded"), dict) else {}
    return Found(
        query=query, passages=tuple(_passage(hit) for hit in said["hits"][:MAX_HITS]),
        read_as=read_as["role"] if isinstance(read_as, dict) and isinstance(
            read_as.get("role"), str) else "",
        pending=tuple(_texts(said.get("searching_also_in"))[:MAX_PENDING]) if pending else (),
        left_out=_number(excluded.get("places_matched")) or 0)


def _passage(hit: dict) -> Passage:
    superseded = hit.get("superseded_by")
    return Passage(
        document_id=_identity(hit["document_id"]), version=_number(hit.get("document_version")),
        title=_text(hit.get("title") or ""), url=_link(hit.get("url")),
        excerpt=_text(hit["excerpt"]), section=tuple(_texts(hit.get("section_path"))),
        place=tuple(_texts(hit.get("place"))), source_kind=_text(hit.get("source_kind") or ""),
        scope=_text(hit.get("scope") or ""), observed_at=_text(hit.get("observed_at") or ""),
        classification=_text(hit.get("classification") or ""),
        deprecated=hit.get("deprecated") is True,
        superseded_by=Elsewhere(document_id=_identity(superseded["document_id"]),
                                title=_text(superseded.get("title") or ""),
                                url=_link(superseded.get("url")))
        if isinstance(superseded, dict) else None)


def _text(value) -> str:
    if not isinstance(value, str):
        raise TypeError("not text")
    return value


def _texts(value) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise TypeError("not a list")
    return [_text(each) for each in value]


def _identity(value) -> str:
    """A document's id as the service gives every one: a UUID, or the search is not one — an id
    is written into the role's file, and one the service did not shape is a line nobody wrote."""
    return str(uuid.UUID(_text(value)))


def _link(value) -> str | None:
    """An address a person opens — `http(s)://` and nothing that ends a line — or None, said as
    "no address given": a `javascript:` link or one carrying a line break is no address."""
    if not isinstance(value, str) or any(ch.isspace() or ord(ch) < 32 for ch in value):
        return None
    parts = urlsplit(value)
    return value if parts.scheme in ("http", "https") and parts.netloc else None


def _number(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None
