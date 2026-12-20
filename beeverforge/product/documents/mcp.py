"""Read a product's documents from an MCP resource server into the same index (#274, ADR-0053).

MCP IS THE PROTOCOL; NO VENDOR IS THE CORE'S. The row speaks JSON-RPC over HTTP's Streamable HTTP
transport (`initialize`, `notifications/initialized`, `resources/list` with its cursor, and
`resources/read`), takes the resource's `text` or base64 `blob`, and turns each in-scope resource
into a `DocumentRecord` through the same `_Rows`, extraction rows, reader, store and locks the file
source uses. Its `path` is a store key under `mcp/`; its citation is the resource URI and the
version the server gave it (the content digest when the server gives none).

NOTHING OUTSIDE THE NAMED SCOPES IS READ — EVEN WHEN THE SERVER LISTS IT. A scope is a resource
URI prefix with a boundary (`wiki://finance` covers `wiki://finance/page` and never
`wiki://finance-evil/page`). The client checks the list entry before asking for content, checks
again on the content's own URI, ignores any extra content a server adds for another resource, and
never dereferences a URI itself: content only comes from `resources/read`.

THE SERVER'S CREDENTIAL IS READ THROUGH THE CREDENTIAL STORE AT EACH PASS, sent as a Bearer token
to the one configured https (or loopback http) address, redirects are not followed, and it appears
in no log line, sentence, record or index. A server that cannot be reached, refuses the credential,
answers something that is not JSON-RPC, or sends back too much is one sentence in the pass's
`failed_sources`: what could not be read is said, never silent, and the file source still runs.

CONTENT IS MATERIAL, NEVER INSTRUCTIONS. A page is extracted as text and indexed as a document;
nothing in it executes, no link in it is followed, and the role's search quotes it as evidence.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import logging
import re
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from beeverforge import __version__
from beeverforge.adapters.credential_store import registry as credential_store
from beeverforge.product.documents.ingest import (
    TOLD_PER_PASS,
    Report,
    _entry,
    _needs_reading,
    _read_with_model,
    _record,
    _reread,
    _Rows,
    _told_where,
    max_bytes,
)
from beeverforge.product.documents.reading import Reader
from beeverforge.product.documents.store import MCP_PREFIX, Store
from beeverforge.util.filelock import Waited

log = logging.getLogger("beeverforge.documents.mcp")

#: How long one MCP HTTP request may take.
DEFAULT_TIMEOUT_SECONDS = 10.0
#: The most one JSON-RPC response may weigh.
MAX_RESPONSE_BYTES = 8_000_000
#: The most pages a `resources/list` cursor may walk, and the most resources one pass lists.
MAX_PAGES = 100
MAX_RESOURCES = 10_000
#: The protocol revision this client speaks in `initialize` and sends on later calls.
PROTOCOL_VERSION = "2025-06-18"
_LOOPBACK_NAMES = frozenset({"localhost"})
_SCOPE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://[^\s\x00-\x1f]+$")

#: Media type → document type for the extraction rows. A suffix on the resource's name or URI is
#: consulted when the media type says nothing.
_MIME_TYPES = {
    "text/markdown": "markdown", "text/x-markdown": "markdown",
    "text/plain": "text", "text/csv": "text", "text/tab-separated-values": "text",
    "application/json": "text", "application/yaml": "text", "text/yaml": "text",
    "text/html": "html", "application/xhtml+xml": "html",
    "text/xml": "text", "application/xml": "text",
    "message/rfc822": "email", "application/pdf": "pdf",
    "image/png": "image", "image/jpeg": "image", "image/gif": "image", "image/webp": "image",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/msword": "legacy-office", "application/vnd.ms-excel": "legacy-office",
    "application/vnd.ms-powerpoint": "legacy-office",
}


class McpSourceError(RuntimeError):
    """The MCP source could not be read; the sentence names no secret."""


def _loopback(host: str) -> bool:
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def checked_endpoint(endpoint: str) -> str:
    """The configured server address, validated: https (or http to loopback), no userinfo, query
    or fragment — a bearer token goes to one configured address and no other."""
    said = str(endpoint or "").strip()
    if not said:
        raise McpSourceError("the MCP document source names no endpoint "
                             "(product.documents.endpoint)")
    parts = urlsplit(said)
    host = parts.hostname or ""
    if parts.scheme not in ("https", "http") or not host:
        raise McpSourceError("the MCP document source's endpoint is not an http(s) address")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise McpSourceError("the MCP document source's endpoint carries more than a place "
                             "(userinfo, a query or a fragment)")
    if parts.scheme == "http" and not _loopback(host):
        raise McpSourceError("the MCP document source's endpoint is plain http to another machine, "
                             "and its credential would cross the network in clear: give its "
                             "https address")
    return said


def checked_scopes(scopes: Iterable[str]) -> tuple[str, ...]:
    """The configured scopes, each a non-empty resource URI prefix with a boundary. A source must
    name at least one — no scopes reads nothing and is a configuration mistake, not a filter."""
    out: list[str] = []
    for raw in scopes or ():
        scope = str(raw or "").strip()
        if not scope:
            continue
        if not _SCOPE_RE.match(scope):
            raise McpSourceError(f"the MCP document source's scope {scope!r} is not a resource URI "
                                 f"prefix")
        if scope not in out:
            out.append(scope)
    if not out:
        raise McpSourceError("the MCP document source names no scopes — name at least one "
                             "resource URI prefix to read")
    return tuple(out)


def in_scope(uri: str, scopes: Iterable[str]) -> bool:
    """Whether `uri` is inside one of `scopes`. A scope matches itself or a path BELOW it; it
    never matches a sibling whose name merely starts with its text (`wiki://finance` does not
    cover `wiki://finance-evil`)."""
    target = str(uri or "")
    if not target or any(ch.isspace() or ord(ch) < 32 for ch in target):
        return False
    for raw in scopes:
        base = str(raw or "").strip().rstrip("/")
        if base and (target == base or target.startswith(base + "/")):
            return True
    return False


def path_for(uri: str) -> str:
    """A stable store path under `mcp/` for one resource URI: readable where the URI is, and
    safe as a path, with a short digest so two URIs that read alike never collide."""
    parts = urlsplit(uri)
    raw = "/".join(filter(None, (parts.scheme, parts.netloc, parts.path, parts.query)))
    segments = re.split(r"[^A-Za-z0-9._-]+", raw)
    kept = [s for s in segments if s and s not in (".", "..") and not s.startswith(".")]
    slug = "/".join(kept)[:180].strip("/") or "resource"
    digest = hashlib.sha256(uri.encode("utf-8")).hexdigest()[:10]
    return f"{MCP_PREFIX}{slug}-{digest}"


def _version(item: dict) -> str:
    raw = item.get("version")
    if raw is None and isinstance(item.get("_meta"), dict):
        raw = item["_meta"].get("version")
    if isinstance(raw, bool) or raw is None:
        return ""
    if isinstance(raw, (str, int)):
        said = str(raw).strip()
        return said if len(said) <= 120 and not any(ch.isspace() or ord(ch) < 32 for ch in said) \
            else ""
    return ""


def _doc_type(mime: str, name: str, uri: str, *, text_content: bool) -> str:
    base = str(mime or "").split(";", 1)[0].strip().lower()
    if base in _MIME_TYPES:
        return _MIME_TYPES[base]
    from beeverforge.adapters.extract.registry import document_type

    for candidate in (name, uri):
        found = document_type(str(candidate or ""))
        if found:
            return found
    return "text" if text_content else ""


def _sse_messages(text: str) -> list[str]:
    """The `data` payloads of a server-sent event stream, one per event."""
    out, data = [], []
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line:
            if data:
                out.append("\n".join(data))
                data = []
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        if field == "data":
            data.append(value[1:] if value.startswith(" ") else value)
    if data:
        out.append("\n".join(data))
    return out


def _read_response(raw: bytes, content_type: str, request_id) -> dict:
    """The JSON-RPC answer to `request_id` from a JSON or SSE body, with a server's error message
    not repeated in ours (it could echo anything, a credential included)."""
    if "text/event-stream" in content_type.lower():
        messages = []
        for payload in _sse_messages(raw.decode("utf-8", errors="replace")):
            try:
                loaded = json.loads(payload)
            except ValueError:
                continue
            if isinstance(loaded, dict):
                messages.append(loaded)
        answer = next((m for m in messages if m.get("id") == request_id
                       and ("result" in m or "error" in m)), None)
        if answer is None:
            raise McpSourceError("the MCP server sent no answer to the request in its event stream")
    else:
        try:
            answer = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, ValueError):
            raise McpSourceError("the MCP server answered something that is not JSON-RPC") from None
        if not isinstance(answer, dict):
            raise McpSourceError("the MCP server answered something that is not JSON-RPC")
    if "error" in answer and answer["error"] is not None:
        error = answer["error"]
        code = error.get("code") if isinstance(error, dict) else None
        raise McpSourceError(f"the MCP server refused the request (JSON-RPC error {code})")
    if "result" not in answer:
        raise McpSourceError("the MCP server answered without a result")
    return answer


class _Client:
    """One MCP session over Streamable HTTP: initialize, list resources, read a resource."""

    def __init__(self, *, endpoint: str, scopes: tuple[str, ...], token_env: str = "",
                 timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self.endpoint = endpoint
        self.scopes = scopes
        self.token_env = token_env
        self.timeout = timeout
        self._session = ""
        self._protocol = PROTOCOL_VERSION
        self._id = 0
        self._http: httpx.Client | None = None

    def __enter__(self) -> _Client:
        self._http = httpx.Client(timeout=self.timeout, follow_redirects=False)
        return self

    def __exit__(self, *_exc) -> None:
        if self._http is not None:
            self._http.close()
            self._http = None

    def _token(self) -> str:
        if not self.token_env:
            return ""
        found = credential_store.look(self.token_env)
        if found.refused:
            raise McpSourceError(f"the MCP document source's credential {self.token_env!r} was "
                                 f"refused by the credential store")
        if not found.value or not found.value.strip():
            raise McpSourceError(f"the MCP document source's credential {self.token_env!r} holds "
                                 f"no secret")
        value = found.value.strip()
        if "\r" in value or "\n" in value:
            raise McpSourceError("the MCP document source's credential carries a line break")
        return value

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": self._protocol}
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        token = self._token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _request(self, method: str, params: dict | None = None, *, notify: bool = False):
        assert self._http is not None
        message: dict = {"jsonrpc": "2.0", "method": method}
        if not notify:
            self._id += 1
            message["id"] = self._id
        if params is not None:
            message["params"] = params
        headers = self._headers()
        try:
            with self._http.stream("POST", self.endpoint, json=message,
                                   headers=headers) as response:
                status = response.status_code
                content_type = response.headers.get("content-type", "")
                session = response.headers.get("mcp-session-id")
                raw = bytearray()
                for chunk in response.iter_bytes():
                    raw += chunk
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise McpSourceError(f"the MCP server sent back more than "
                                             f"{MAX_RESPONSE_BYTES} bytes")
        except McpSourceError:
            raise
        except httpx.TimeoutException:
            raise McpSourceError(f"the MCP server did not answer within {self.timeout:g} seconds") \
                from None
        except httpx.HTTPError as exc:
            raise McpSourceError(f"the MCP server could not be reached ({type(exc).__name__})") \
                from None
        if status == 401:
            raise McpSourceError("the MCP server refused the credential (HTTP 401)")
        if status == 403:
            raise McpSourceError("the MCP server refused the request (HTTP 403)")
        if not 200 <= status < 300:
            raise McpSourceError(f"the MCP server answered HTTP {status}")
        if session and not notify:
            self._session = session.strip()
        if notify:
            return None
        answer = _read_response(bytes(raw), content_type, message["id"])
        return answer["result"], answer

    def initialise(self) -> None:
        result, _ = self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "beeverforge", "version": __version__},
        })
        if isinstance(result, dict):
            protocol = result.get("protocolVersion")
            if isinstance(protocol, str) and len(protocol) <= 32 and protocol.strip():
                self._protocol = protocol.strip()
        self._request("notifications/initialized", notify=True)

    def resources(self) -> list[dict]:
        """Every resource the server lists, across its cursor pages, bounded."""
        out: list[dict] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        pages = 0
        while True:
            params = {"cursor": cursor} if cursor else {}
            result, _ = self._request("resources/list", params)
            if not isinstance(result, dict) or not isinstance(result.get("resources"), list):
                raise McpSourceError("the MCP server's resources/list answer is not a resource "
                                     "list")
            for item in result["resources"]:
                if not isinstance(item, dict):
                    raise McpSourceError("the MCP server listed a resource that is not an object")
                uri = item.get("uri")
                if not isinstance(uri, str) or not uri.strip() or len(uri) > 4096:
                    raise McpSourceError("the MCP server listed a resource with no usable URI")
                out.append(item)
                if len(out) > MAX_RESOURCES:
                    raise McpSourceError(f"the MCP server listed more than {MAX_RESOURCES} "
                                         f"resources")
            next_cursor = result.get("nextCursor")
            if not isinstance(next_cursor, str) or not next_cursor:
                return out
            if next_cursor in seen_cursors:
                raise McpSourceError("the MCP server's resources/list cursor repeated")
            seen_cursors.add(next_cursor)
            cursor = next_cursor
            pages += 1
            if pages > MAX_PAGES:
                raise McpSourceError(f"the MCP server's resources/list walked more than "
                                     f"{MAX_PAGES} pages")

    def read_resource(self, item: dict) -> tuple[bytes | None, str, str, bool]:
        """`(data, why, mimeType, from_text)` for one listed resource. Content the server adds for
        another URI is ignored; no URI is opened here — content arrives only in this answer."""
        uri = str(item.get("uri") or "")
        try:
            result, _ = self._request("resources/read", {"uri": uri})
        except McpSourceError as exc:
            return None, str(exc), str(item.get("mimeType") or ""), False
        if not isinstance(result, dict) or not isinstance(result.get("contents"), list):
            return None, "the MCP server returned no resource contents", \
                str(item.get("mimeType") or ""), False
        limit = max_bytes()
        for content in result["contents"]:
            if not isinstance(content, dict):
                continue
            content_uri = content.get("uri")
            if isinstance(content_uri, str) and content_uri.strip():
                if content_uri != uri:
                    continue
                if not in_scope(content_uri, self.scopes):
                    continue
            mime = str(content.get("mimeType") or item.get("mimeType") or "")
            if isinstance(content.get("text"), str):
                data = content["text"].encode("utf-8")
                if len(data) > limit:
                    return None, f"larger than the {limit} bytes this deployment reads from a " \
                                 f"resource ({len(data)} bytes) — it was not read", mime, True
                return data, "", mime, True
            blob = content.get("blob")
            if isinstance(blob, str):
                try:
                    data = base64.b64decode(blob, validate=True)
                except Exception as exc:  # noqa: BLE001 — a blob that is not base64 is a refusal
                    return None, (f"the MCP server sent a blob that is not base64 "
                                  f"({type(exc).__name__})"), mime, False
                if len(data) > limit:
                    return None, f"larger than the {limit} bytes this deployment reads from a " \
                                 f"resource ({len(data)} bytes) — it was not read", mime, False
                return data, "", mime, False
        return None, "the MCP server returned no content for this resource", \
            str(item.get("mimeType") or ""), False


# ── the pass ────────────────────────────────────────────────────────────────────────────────────

def ingest_mcp(project, *, endpoint: str, scopes: Iterable[str], token_env: str = "",
               reader: Reader | None = None, terms: Iterable[str] = (),
               announce: Callable[..., bool] | None = None, conversation: str = "",
               budget_seconds: float | None = None, clock: Callable[[], float] = time.monotonic,
               store: Store | None = None, commit: str = "", **ignored) -> Report:
    """Read every resource inside `scopes` from the MCP server at `endpoint` into the product's
    document store, under the same rules as the file source. Never raises for the server or a
    document: what could not be read is in `failed_sources` or `unreadable`."""
    from beeverforge.product.documents import ingest as ingest_mod
    from beeverforge.product.documents.ingest import announce as default_announce
    from beeverforge.product.key import product_key

    key = product_key(project)
    report = Report(product=key)
    try:
        address = checked_endpoint(endpoint)
        named_scopes = checked_scopes(scopes)
    except McpSourceError as exc:
        report.failed_sources.append(f"mcp: {exc}")
        log.warning("BEEVERFORGE_MCP_SOURCE_FAILED project=%s %s", key, exc)
        return report
    store = store or Store(key)
    report_announce = announce or default_announce
    try:
        known = store.index()["paths"]
    except (OSError, ValueError) as exc:
        log.warning("[%s] the document index could not be read (%s) — every MCP resource is "
                    "hashed again; nothing is extracted twice, the records decide that", key, exc)
        known = {}
    first = not any(not p.startswith(MCP_PREFIX) for p in known)
    reader = reader or ingest_mod.ModelReader(project=project)
    rows = _Rows(project)
    terms = [str(t) for t in terms]
    now = datetime.now(UTC).isoformat(timespec="seconds")
    changed: dict[str, dict] = {}
    removed: list[str] = []
    seen: set[str] = set()
    deadline = None if budget_seconds is None else clock() + budget_seconds

    def flush() -> None:
        store.update_index(dict(changed), removed=list(removed), checked_at=now, commit=commit)
        changed.clear()
        removed.clear()

    try:
        with _Client(endpoint=address, scopes=named_scopes, token_env=token_env) as client:
            client.initialise()
            listed = client.resources()
            inside = [item for item in listed
                      if in_scope(str(item.get("uri") or ""), named_scopes)]
            for number, item in enumerate(inside):
                if deadline is not None and clock() > deadline:
                    report.left = len(inside) - number
                    break
                uri = str(item["uri"])
                path = path_for(uri)
                seen.add(path)
                data, why, mime, from_text = client.read_resource(item)
                if data is None:
                    digest = hashlib.sha256(f"unreadable:{uri}:{why}".encode()).hexdigest()
                    found = ingest_mod._Read(digest=digest, size=0, mtime_ns=0, data=None, why=why)
                else:
                    digest = hashlib.sha256(data).hexdigest()
                    found = ingest_mod._Read(digest=digest, size=len(data), mtime_ns=0, data=data)
                version = _version(item) or digest
                line = known.get(path) or {}
                if store.has(path, digest):
                    report.unchanged += 1
                    if line.get("reading") == "pending":
                        _reread(project, store, path, found, reader, report, changed)
                    elif line.get("digest") != digest or line.get("mtime_ns") != 0:
                        kept = store.get(path, digest)
                        if kept is not None:
                            changed[path] = _entry(kept, found)
                    continue
                lock = store.version_lock(path, digest)
                try:
                    lock.acquire(timeout=0)
                except Waited:
                    report.busy.append(path)
                    continue
                try:
                    if store.has(path, digest):
                        report.unchanged += 1
                        continue
                    doc_type = _doc_type(mime, str(item.get("name") or item.get("title") or ""),
                                         uri, text_content=from_text)
                    title = str(item.get("title") or item.get("name") or "").strip()[:300]
                    made = _record(project, key, None, path, found, rows=rows, commit=commit,
                                   now=now, terms=terms, doc_type=doc_type, title=title,
                                   source_kind="mcp", source_uri=uri, source_version=version)
                    if _needs_reading(made):
                        made = _read_with_model(made, reader)
                    store.put(made)
                finally:
                    lock.release()
                report.ingested.append(path)
                if not made.readable:
                    report.unreadable.append((path, made.reason))
                changed[path] = _entry(made, found)
                where = _told_where(made, brought_to=conversation, scheduled=True, first=first,
                                    new=path not in known)
                if where is not None and report.told >= TOLD_PER_PASS:
                    report.untold += 1
                elif where is not None:
                    try:
                        if report_announce(project, made, conversation=where):
                            report.told += 1
                    except Exception:  # noqa: BLE001 — the record is written; only telling failed
                        log.warning("[%s] could not announce %s", key, path, exc_info=True)
                if len(changed) >= 50:
                    flush()
            if not report.left:
                for path in known:
                    if path.startswith(MCP_PREFIX) and path not in seen:
                        removed.append(path)
                        report.removed.append(path)
    except McpSourceError as exc:
        report.failed_sources.append(f"mcp: {exc}")
        log.warning("BEEVERFORGE_MCP_SOURCE_FAILED project=%s %s", key, exc)
    except Exception as exc:  # noqa: BLE001 — a broken source is said, never the file pass lost
        log.warning("BEEVERFORGE_MCP_SOURCE_FAILED project=%s %s", key, type(exc).__name__,
                    exc_info=True)
        report.failed_sources.append(f"mcp: the source failed ({type(exc).__name__})")
    flush()
    log.info("BEEVERFORGE_MCP_PASS product=%s %s", key, report.sentence())
    return report
