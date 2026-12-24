"""MCP resource server as a document source (#274)."""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import logging
import re
import time
from datetime import UTC, datetime
from urllib.parse import unquote, urlsplit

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
from beeverforge.product.documents.store import MCP_PREFIX, Store
from beeverforge.util.filelock import Waited

log = logging.getLogger("beeverforge.documents.mcp")
DEFAULT_TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 8_000_000
MAX_PAGES, MAX_RESOURCES = 100, 10_000
PROTOCOL_VERSION = "2025-06-18"
_LOOPBACK_NAMES = frozenset({"localhost"})
_SCOPE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://[^\s\x00-\x1f]+$")
_MIME_TYPES = {
    "text/markdown": "markdown", "text/x-markdown": "markdown", "text/plain": "text",
    "text/csv": "text", "text/tab-separated-values": "text", "application/json": "text",
    "application/yaml": "text", "text/yaml": "text", "text/html": "html",
    "application/xhtml+xml": "html", "text/xml": "text", "application/xml": "text",
    "message/rfc822": "email", "application/pdf": "pdf", "image/png": "image",
    "image/jpeg": "image", "image/gif": "image", "image/webp": "image",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/msword": "legacy-office", "application/vnd.ms-excel": "legacy-office",
    "application/vnd.ms-powerpoint": "legacy-office",
}


class McpSourceError(RuntimeError):
    pass


class McpUnreachable(McpSourceError):
    """The server did not answer, or refused the credential: the next request would fare no
    better, so a pass stops here."""


class McpTooLarge(McpSourceError):
    """An answer over `MAX_RESPONSE_BYTES`: the resource's own problem, not the server's."""


def _loopback(host):
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def checked_endpoint(endpoint):
    said = str(endpoint or "").strip()
    if not said:
        raise McpSourceError("the MCP source names no endpoint (product.documents.endpoint)")
    parts = urlsplit(said)
    host = parts.hostname or ""
    if parts.scheme not in ("https", "http") or not host:
        raise McpSourceError("the MCP source's endpoint is not an http(s) address")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise McpSourceError("the MCP endpoint carries userinfo, a query or a fragment")
    if parts.scheme == "http" and not _loopback(host):
        raise McpSourceError("the MCP endpoint is plain http off loopback — give its https")
    return said


def checked_scopes(scopes):
    out = []
    for raw in scopes or ():
        scope = str(raw or "").strip()
        if not scope:
            continue
        if not _SCOPE_RE.match(scope):
            raise McpSourceError(f"scope {scope!r} is not a resource URI prefix")
        if scope not in out:
            out.append(scope)
    if not out:
        raise McpSourceError("the MCP source names no scopes to read")
    return tuple(out)


def _climbs(uri):
    """Whether `uri` has a `.` or `..` segment, however encoded: a server resolves it, so a
    prefix says nothing about what such a URI names."""
    said, before = uri, None
    while said != before:
        before, said = said, unquote(said)
    path = said.split("?", 1)[0].split("#", 1)[0].replace("\\", "/")
    return any(segment in (".", "..") for segment in path.split("/"))


def in_scope(uri, scopes):
    target = str(uri or "")
    if not target or any(ch.isspace() or ord(ch) < 32 for ch in target) or _climbs(target):
        return False
    for raw in scopes:
        base = str(raw or "").strip().rstrip("/")
        if base and (target == base or target.startswith(base + "/")):
            return True
    return False


def path_for(uri):
    parts = urlsplit(uri)
    raw = "/".join(filter(None, (parts.scheme, parts.netloc, parts.path, parts.query)))
    kept = [s for s in re.split(r"[^A-Za-z0-9._-]+", raw)
            if s and s not in (".", "..") and not s.startswith(".")]
    slug = "/".join(kept)[:180].strip("/") or "resource"
    return f"{MCP_PREFIX}{slug}-{hashlib.sha256(uri.encode('utf-8')).hexdigest()[:10]}"


def _version(item):
    raw = item.get("version")
    if raw is None and isinstance(item.get("_meta"), dict):
        raw = item["_meta"].get("version")
    if isinstance(raw, bool) or raw is None:
        return ""
    if isinstance(raw, (str, int)):
        said = str(raw).strip()
        return said if len(said) <= 120 and all(ord(c) >= 32 and not c.isspace() for c in said) \
            else ""
    return ""


def _doc_type(mime, name, uri, *, text_content):
    base = str(mime or "").split(";", 1)[0].strip().lower()
    if base in _MIME_TYPES:
        return _MIME_TYPES[base]
    from beeverforge.adapters.extract.registry import document_type

    for candidate in (name, uri):
        found = document_type(str(candidate or ""))
        if found:
            return found
    return "text" if text_content else ""


def _sse_messages(text):
    out, data = [], []
    # NOT `splitlines`: it also cuts at U+2028 and its kin, which a JSON string may hold as is
    for line in re.split(r"\r\n|\r|\n", text):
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


def _read_response(raw, content_type, request_id):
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
            raise McpSourceError("the MCP server sent no answer in its event stream")
    else:
        try:
            answer = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, ValueError):
            raise McpSourceError("the MCP server answered something that is not JSON-RPC") from None
        if not isinstance(answer, dict):
            raise McpSourceError("the MCP server answered something that is not JSON-RPC")
    if answer.get("error") is not None:
        error = answer["error"]
        code = error.get("code") if isinstance(error, dict) else None
        raise McpSourceError(f"the MCP server refused the request (JSON-RPC error {code})")
    if "result" not in answer:
        raise McpSourceError("the MCP server answered without a result")
    return answer["result"]


class _Client:
    def __init__(self, *, endpoint, scopes, token_env="", timeout=DEFAULT_TIMEOUT_SECONDS):
        self.endpoint, self.scopes, self.token_env, self.timeout = (
            endpoint, scopes, token_env, timeout)
        self._session, self._protocol, self._id = "", PROTOCOL_VERSION, 0
        self._http = None

    def __enter__(self):
        self._http = httpx.Client(timeout=self.timeout, follow_redirects=False)
        return self

    def __exit__(self, *_exc):
        if self._http is not None:
            self._http.close()
            self._http = None

    def _token(self):
        if not self.token_env:
            return ""
        found = credential_store.look(self.token_env)
        if found.refused:
            raise McpSourceError(f"the MCP credential {self.token_env!r} was refused")
        if not found.value or not found.value.strip():
            raise McpSourceError(f"the MCP credential {self.token_env!r} holds no secret")
        value = found.value.strip()
        if "\r" in value or "\n" in value:
            raise McpSourceError("the MCP credential carries a line break")
        return value

    def _headers(self):
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": self._protocol}
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        token = self._token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _request(self, method, params=None, *, notify=False):
        message = {"jsonrpc": "2.0", "method": method}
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
                        raise McpTooLarge(f"the MCP server sent over {MAX_RESPONSE_BYTES} bytes")
        except McpSourceError:
            raise
        except httpx.TimeoutException:
            raise McpUnreachable(f"the MCP server did not answer in {self.timeout:g}s") from None
        except httpx.HTTPError as exc:
            raise McpUnreachable(f"the MCP server could not be reached ({type(exc).__name__})") \
                from None
        if status == 401:
            raise McpUnreachable("the MCP server refused the credential (HTTP 401)")
        if status == 403:
            raise McpSourceError("the MCP server refused the request (HTTP 403)")
        if not 200 <= status < 300:
            raise McpSourceError(f"the MCP server answered HTTP {status}")
        if session and not notify:
            self._session = session.strip()
        if notify:
            return None
        return _read_response(bytes(raw), content_type, message["id"])

    def initialise(self):
        result = self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": "beeverforge", "version": __version__}})
        if isinstance(result, dict) and isinstance(result.get("protocolVersion"), str):
            protocol = result["protocolVersion"].strip()
            if protocol and len(protocol) <= 32:
                self._protocol = protocol
        self._request("notifications/initialized", notify=True)

    def resources(self):
        out, cursor, seen, pages = [], None, set(), 0
        while True:
            result = self._request("resources/list", {"cursor": cursor} if cursor else {})
            if not isinstance(result, dict) or not isinstance(result.get("resources"), list):
                raise McpSourceError("the MCP resources/list answer is not a resource list")
            for item in result["resources"]:
                if not isinstance(item, dict):
                    raise McpSourceError("the MCP server listed a resource that is not an object")
                uri = item.get("uri")
                if not isinstance(uri, str) or not uri.strip() or len(uri) > 4096:
                    raise McpSourceError("the MCP server listed a resource with no usable URI")
                out.append(item)
                if len(out) > MAX_RESOURCES:
                    raise McpSourceError(f"the MCP server listed over {MAX_RESOURCES} resources")
            next_cursor = result.get("nextCursor")
            if not isinstance(next_cursor, str) or not next_cursor:
                return out
            if next_cursor in seen:
                raise McpSourceError("the MCP resources/list cursor repeated")
            seen.add(next_cursor)
            cursor, pages = next_cursor, pages + 1
            if pages > MAX_PAGES:
                raise McpSourceError(f"the MCP resources/list walked over {MAX_PAGES} pages")

    def read_resource(self, item):
        """`(bytes, why not, type, whether it came as text)`. A request that failed raises: it
        says nothing about the resource."""
        uri = str(item.get("uri") or "")
        try:
            result = self._request("resources/read", {"uri": uri})
        except McpTooLarge as exc:
            return None, str(exc), str(item.get("mimeType") or ""), False
        if not isinstance(result, dict) or not isinstance(result.get("contents"), list):
            return None, "the MCP server returned no resource contents", \
                str(item.get("mimeType") or ""), False
        limit = max_bytes()
        for content in result["contents"]:
            if not isinstance(content, dict):
                continue
            content_uri = content.get("uri")
            if not isinstance(content_uri, str) or not content_uri.strip() or content_uri != uri:
                continue
            if not in_scope(content_uri, self.scopes):
                continue
            mime = str(content.get("mimeType") or item.get("mimeType") or "")
            if isinstance(content.get("text"), str):
                data = content["text"].encode("utf-8")
                if len(data) > limit:
                    return None, f"resource over {limit} bytes ({len(data)}) — not read", mime, True
                return data, "", mime, True
            blob = content.get("blob")
            if isinstance(blob, str):
                try:
                    data = base64.b64decode(blob, validate=True)
                except Exception as exc:  # noqa: BLE001
                    return None, f"a blob that is not base64 ({type(exc).__name__})", mime, False
                if len(data) > limit:
                    return None, f"resource over {limit} bytes ({len(data)}) — not read", \
                        mime, False
                return data, "", mime, False
        return None, "the MCP server returned no content for this resource", \
            str(item.get("mimeType") or ""), False


def ingest_mcp(project, *, endpoint, scopes, token_env="", reader=None, terms=(),
               announce=None, conversation="", budget_seconds=None, clock=time.monotonic,
               store=None, commit="", **ignored):
    from beeverforge.product.documents import ingest as ingest_mod
    from beeverforge.product.documents.ingest import announce as default_announce
    from beeverforge.product.key import product_key

    key = product_key(project)
    report = Report(product=key)
    try:
        address, named_scopes = checked_endpoint(endpoint), checked_scopes(scopes)
    except McpSourceError as exc:
        report.failed_sources.append(f"mcp: {exc}")
        log.warning("BEEVERFORGE_MCP_SOURCE_FAILED project=%s %s", key, exc)
        return report
    store = store or Store(key)
    report_announce = announce or default_announce
    try:
        known = store.index()["paths"]
    except (OSError, ValueError) as exc:
        log.warning("[%s] the index could not be read (%s) — every MCP resource is hashed again",
                    key, exc)
        known = {}
    first = not any(not p.startswith(MCP_PREFIX) for p in known)
    reader = reader or ingest_mod.ModelReader(project=project)
    rows, terms = _Rows(project), [str(t) for t in terms]
    now = datetime.now(UTC).isoformat(timespec="seconds")
    changed, removed, seen, changed_count = {}, [], set(), 0
    deadline = None if budget_seconds is None else clock() + budget_seconds
    failed, why_failed, stopped = 0, "", False

    def more():
        return deadline is None or clock() <= deadline

    def flush():
        store.update_index(dict(changed), removed=list(removed), checked_at=now, commit=commit)
        changed.clear()
        removed.clear()

    try:
        with _Client(endpoint=address, scopes=named_scopes, token_env=token_env) as client:
            client.initialise()
            inside = [item for item in client.resources()
                      if in_scope(str(item.get("uri") or ""), named_scopes)]
            for number, item in enumerate(inside):
                if not more():
                    report.left = len(inside) - number
                    break
                uri = str(item["uri"])
                path = path_for(uri)
                seen.add(path)
                try:
                    data, why, mime, from_text = client.read_resource(item)
                except McpSourceError as exc:
                    failed, why_failed = failed + 1, why_failed or str(exc)
                    if isinstance(exc, McpUnreachable):
                        stopped, failed = True, failed + len(inside) - number - 1
                        break
                    continue
                if data is None:
                    found = ingest_mod._Read(digest=hashlib.sha256(
                        f"unreadable:{uri}:{why}".encode()).hexdigest(), size=0, mtime_ns=0,
                        data=None, why=why)
                    digest = found.digest
                else:
                    digest = hashlib.sha256(data).hexdigest()
                    found = ingest_mod._Read(digest=digest, size=len(data), mtime_ns=0, data=data)
                version = _version(item) or digest
                line = known.get(path) or {}
                if store.has(path, digest):
                    report.unchanged += 1
                    if line.get("reading") == "pending":
                        _reread(project, store, path, found, reader, report, changed, more)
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
                        made = _read_with_model(made, reader, more)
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
                    except Exception:  # noqa: BLE001
                        log.warning("[%s] could not announce %s", key, path, exc_info=True)
                changed_count += 1
                if changed_count >= 50:
                    flush()
                    changed_count = 0
            if failed:
                said = (f"{failed} resource(s) could not be read ({why_failed}) — what was read "
                        f"of them before is kept")
                report.failed_sources.append(f"mcp: {said}")
                log.warning("BEEVERFORGE_MCP_SOURCE_FAILED project=%s %s", key, said)
            if not report.left and not stopped:
                for path in known:
                    if path.startswith(MCP_PREFIX) and path not in seen:
                        removed.append(path)
                        report.removed.append(path)
    except McpSourceError as exc:
        report.failed_sources.append(f"mcp: {exc}")
        log.warning("BEEVERFORGE_MCP_SOURCE_FAILED project=%s %s", key, exc)
    except Exception as exc:  # noqa: BLE001
        log.warning("BEEVERFORGE_MCP_SOURCE_FAILED project=%s %s", key, type(exc).__name__,
                    exc_info=True)
        report.failed_sources.append(f"mcp: the source failed ({type(exc).__name__})")
    flush()
    log.info("BEEVERFORGE_MCP_PASS product=%s %s", key, report.sentence())
    return report
