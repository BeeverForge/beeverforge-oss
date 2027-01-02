"""The core's API — observability + management over the job journal.

Not a new system: it reads the registry (projects) and the JobEvent journal (what
each job is doing, live) and triggers runs into the worker. It serves no page: the panel is an
image of its own in front of it (ADR-0059). Run with `beeverforge serve`.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import functools
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import Future
from concurrent.futures import wait as wait_for_futures
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field, replace
from html import escape as _h
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal, NamedTuple
from urllib.parse import parse_qsl, quote, urlencode

from dotenv import load_dotenv
from fastapi import (
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.routing import Match, WebSocketRoute, compile_path

from beeverforge import __version__, actions, doors, former_names, presentation
from beeverforge.adapters.abilities import FORGE
from beeverforge.api import event_feed, event_follow, read_models
from beeverforge.api.events import ENDED
from beeverforge.api.project_route import AboutItsProject
from beeverforge.contracts.project import Project
from beeverforge.floor import reading as _floor_reading
from beeverforge.floor.reading import INTAKE_TTL_S as _INTAKE_TTL_S
from beeverforge.identity import oidc as _sso
from beeverforge.identity.base import REGISTER_PATH as _REGISTER_PATH
from beeverforge.identity.base import confinement_of
from beeverforge.observability import factory_health, health
from beeverforge.observability.panel_models import PanelPublisher
from beeverforge.paths import events_file, project_log_dir
from beeverforge.registry import ProjectRegistry
from beeverforge.runtime.temporal.vocabulary import EngineUnreachable
from beeverforge.util.beside import beside
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.panel")
#: The gate's confinement refusals are logged on the API logger, as the module's audit lines.
api_log = logging.getLogger("beeverforge.api")

def _load_environment() -> None:
    """Pick up `.env` WHEN THE PANEL SERVES, never when it is imported.

    This was a bare `load_dotenv()` at module scope — the exact defect `beeverforge/cli.py` already
    carries a docstring about, surviving in a second entry point. Importing this module mutated
    the whole process's environment, and the harness axis is what made it visible again: resolving
    a project's model gave `opus` from a `.env` that nothing in the caller had asked for, so the
    cockpit reported a model no registry had chosen and a route derived from it.

    Worse in a test run than in production. `pytest-randomly` ordering a test that imports the
    panel ahead of others hands them live `BEEVERFORGE_GH_APP_*` credentials for a real client's
    repository — write-capable, on some seeds and not others.

    A library module must not have side effects on import. `serve()` is the entry point.

    The `.env` read here again may still carry an OpenFactory 0.7 deployment's names, so they are
    carried over to their new names after it, as the command line's entry does (#264).

    Only the working directory's own `.env` is read, never one above the installed package or the
    working directory: a bare `load_dotenv()` walked up from the package's directory (#738).
    """
    load_dotenv(Path.cwd() / ".env")
    former_names.warn(former_names.carry_over())

# NO KEY IS WRITTEN TO DISK AT IMPORT (#742). This block copied an App key delivered as content
# into a temp file and pointed `BEEVERFORGE_GH_APP_KEY` at it, for readers that wanted a path.
# None is left: `credentials.app_private_key` reads the content first and the minter takes it as
# content, so the copy was read by nothing, and it was the one place a stored secret outlived the
# call that used it.

#: What this half of the deployment calls itself when it announces its build (#135). Named here
#: because two places must agree on the spelling — `cli serve`, which announces it, and
#: `_build_report`, which must not compare this process against its own announcement and conclude
#: the deployment agrees with itself.
PANEL_ROLE = "panel"

@contextlib.asynccontextmanager
async def _the_panel_publishes(_app: FastAPI):
    """While this process serves, the floor, jobs, attention and decisions are published through
    the deployment's sink on the board's cadence (#641) — see `_publish_the_panel_models`."""
    global _panel_loop
    from beeverforge.memory import sealed
    from beeverforge.observability import forward_sender

    # where the key of the conversations comes from (ADR-0070), said at every start
    await asyncio.to_thread(sealed.say_at_start, logging.getLogger("beeverforge.panel"))
    _panel_loop = asyncio.get_running_loop()
    task = asyncio.create_task(_publish_the_panel_models())
    # TOLD WHILE THIS PROCESS SERVES, not when the module is imported: a process that only imports
    # the app (a test, a script) publishes nothing to a sink it never chose
    actions.on_performed(_publish_after)
    forward_sender.start()  # sends what waits for the telemetry collector, when one is set (#507)
    try:
        yield
    finally:
        actions.stop_telling(_publish_after)
        _panel_loop = None
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title=os.environ.get("BEEVERFORGE_PLATFORM_NAME", "BeeverForge"),
              version=__version__, lifespan=_the_panel_publishes)


@app.exception_handler(RequestValidationError)
async def _a_malformed_audit_filter(request: Request, exc: RequestValidationError) -> JSONResponse:
    """A malformed audit filter is a 400 in one sentence, as its contract says (#203) — including
    a `limit` that is not a whole number, which FastAPI would otherwise answer with its 422 list."""
    if request.url.path in ("/api/audit", "/api/v1/audit"):
        names = sorted({str(error["loc"][-1]) for error in exc.errors() if error.get("loc")})
        name = names[0] if names else "filter"
        from beeverforge.observability import audit

        detail = (f"limit must be a whole number between 1 and {audit.MAX_LIMIT}."
                  if name == "limit" else f"{name} is not a valid value.")
        return JSONResponse({"detail": detail}, status_code=400)
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(EngineUnreachable)
async def _the_engine_did_not_answer(request: Request, exc: EngineUnreachable) -> JSONResponse:
    """An engine that did not answer is a 503 that says so, from every route (#674).

    #161 bounded every read somebody waits for, and the read raises `EngineUnreachable` when the
    engine runs out of time. The routes written before it caught only a failed `connect()`, so the
    bounded read escaped them: in journey 0 the panel answered 103 requests with a 500 and a
    ~200-line traceback each, from `/api/inbox` and `/api/coordinator/messages`, where the route's
    own contract is a 503. ONE HANDLER, NOT A `try` IN EACH ROUTE, so the next route that reads the
    engine cannot forget it — `tests/test_no_route_answers_500_when_the_engine_does_not_answer.py`
    calls every route with an engine that does not answer.

    ONE LINE IN THE LOG, NO TRACEBACK: an engine that is slow is a state of the deployment, said
    where it happens; the stack of the route that met it says nothing more."""
    log.warning("%s %s: durable engine unreachable: %s", request.method, request.url.path, exc)
    return JSONResponse({"detail": f"durable engine unreachable: {str(exc)[:150]}"},
                        status_code=503)


# EVERY ROUTE IS BUILT WITH THIS CLASS, AND IT HAS TO BE SET BEFORE THE FIRST ONE (#681): a route
# whose path takes `{project}` runs its handler inside `logs.about(...)`, so each JSON log line it
# writes says the project, and the product it belongs to. Routes that name no project are built
# exactly as FastAPI builds them. THE GATE'S OWN RULE IS HANDED IN, so only a request for a path
# the gate guards may ask for the products to be read again, and the shell, open to anybody, asks
# for nothing (second review of #818) — late-bound, because `_gated` is defined below, beside the
# gate it belongs to.
app.router.route_class = AboutItsProject.gated_by(lambda path: _gated(path))

@app.middleware("http")
async def _panel_gate(request: Request, call_next):
    """Gate EVERY /api/* route on a credential the deployment configured — reads included.

    THE SECOND GATE C-26 MISSED, found by the adversarial review of that very commit. The
    identity work taught `require_auth` about per-person tokens and never touched this
    middleware, which still compared against `BEEVERFORGE_PANEL_TOKEN` alone. Two live failures:
    mid-migration (both variables set) a personal token was 401'd on every route before
    `require_auth` ever ran; migrated (per-person tokens only) the middleware saw no shared
    token and DISABLED ITSELF — every read endpoint on an internet-facing panel open, the
    exact direction the whole gate exists to never fail in. Both gates now ask the SAME
    identity provider, so they cannot drift again.

    The credential may arrive as a Bearer header (fetch), a same-origin cookie, or a
    ?token= query param — the last because EventSource (SSE) cannot set headers. Nothing
    configured → open (the local-development posture). A front end's own files stay open; they
    are useless without a credential for the API.

    IT GATES SCOPE TOO, AND HAS TO. `perform` refuses a scoped credential the rows outside its
    area — but that is the WRITE path, and #98's whole point is a business analyst "who has no
    access to the jobs dashboard". The dashboard is READS: `/api/temporal/jobs`, `/api/projects`,
    `/api/inbox`. Scoping only the actions would have left a BA able to watch every job, every
    client's board and every word the factory has said, and merely unable to click. That is not
    the thing the card asked for."""
    # A CORS PREFLIGHT CARRIES NO CREDENTIAL, BY SPEC (#145). The browser sends `OPTIONS` before
    # the real request and attaches nothing — so gating it 401s every cross-origin call before it
    # is made, and the CORS support added for a customer's own dashboard would never work once.
    # Answering a preflight discloses only which methods and headers are permitted; the request
    # that follows is gated exactly as before.
    if request.method == "OPTIONS" and request.headers.get("access-control-request-method"):
        return await call_next(request)
    facts: dict = {}
    refused = await _ask_the_gate(request.url.path, _credential_of(request), request.url.query,
                                  request.method, facts)
    if refused is not None:
        return JSONResponse(refused.body, status_code=refused.status)
    request.state.confined_to = facts.get("projects")
    request.state.subject = facts.get("subject")
    return await call_next(request)


# ── SOMEBODY ELSE'S DASHBOARD ───────────────────────────────────────────────────────────────────
#
# CLOSED UNTIL A DEPLOYMENT SAYS OTHERWISE, and the default is the point. This API is now the way a
# customer builds their own panel or wires the floor into something else (#144) — and without CORS
# that is impossible: a browser on another origin cannot read a single one of these routes.
#
# But "allow everything" would mean any page a logged-in operator happens to visit can read their
# whole factory using the cookie in their browser, so the safe default is no cross-origin at all
# and an explicit list to open it. `BEEVERFORGE_PANEL_ORIGINS=https://ops.acme.com,https://…`.
#
# ADDED AFTER THE GATE, so it wraps it: a refusal of the credential is answered by the gate itself,
# and without these headers a page of an admitted origin cannot read it.
#
# `*` IS REFUSED WITH CREDENTIALS ON PURPOSE — the spec forbids the combination, and a deployment
# that asked for both would otherwise get a config that silently does not do what it reads like.
_ORIGINS = [o.strip() for o in os.environ.get("BEEVERFORGE_PANEL_ORIGINS", "").split(",")
            if o.strip()]
if _ORIGINS:
    from fastapi.middleware.cors import CORSMiddleware

    if "*" in _ORIGINS:
        logging.getLogger("beeverforge.panel").warning(
            "BEEVERFORGE_PANEL_ORIGINS contains `*`, which browsers refuse alongside credentials "
            "— naming the origins explicitly is the only form that works")
    app.add_middleware(CORSMiddleware, allow_origins=_ORIGINS, allow_credentials=True,
                       allow_methods=["GET", "POST"], allow_headers=["authorization",
                                                                     "content-type"])


# ── A PREVIEW OF THE PRODUCT, ON HOSTS OF ITS OWN (ADR-0050 D7) ─────────────────────────────────
#
# Registered AFTER the gate, which makes it the OUTER middleware: a request for any host under the
# preview domain is answered here and never reaches the gate or the panel's routes — and
# a request for the panel never reaches a preview. A preview's door is a key minted by
# `/api/preview/<project>/<unit>` for somebody the panel already let in, exchanged on the
# service's host for a cookie that exists only there.

#: Headers that describe ONE hop and must not be forwarded (RFC 9110 §7.6.1), plus the length this
#: proxy recomputes. `Host` is NOT among them: the browser's is forwarded unchanged (§5.4), so an
#: application's host checks and the absolute URLs it emits are the preview's own.
_HOP = frozenset({"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
                  "trailer", "transfer-encoding", "upgrade", "content-length"})


#: The largest body a preview answers with. A preview is pages and their assets, not downloads.
_PREVIEW_BODY_CAP = 50 * 1024 * 1024
#: How long the router waits for a service to answer. A development server compiling its first
#: page routinely takes more than a minute, so a short read timeout would call a slow start dead.
_PREVIEW_UPSTREAM_TIMEOUT_S = 180.0


def _upstream_timeout(projects, record) -> float:
    """How long the router waits for this preview's services: the operator's
    `upstream_timeout_seconds` for the project the record names, else the default."""
    owner = next((p for p in projects if getattr(p, "name", None) == record.project), None)
    seconds = getattr(getattr(owner, "preview", None), "upstream_timeout_seconds", None)
    return float(seconds) if isinstance(seconds, int) and seconds > 0 else \
        _PREVIEW_UPSTREAM_TIMEOUT_S


def _preview_page(status: int, title: str, text: str) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><title>{_h(title)}</title>"
        f"<body style='font-family:system-ui;max-width:36rem;margin:4rem auto;line-height:1.5'>"
        f"<h1 style='font-size:1.3rem'>{_h(title)}</h1><p>{_h(text)}</p>",
        status_code=status, headers=_NO_CACHE)


def _is_ours(name: str) -> bool:
    """A cookie this platform sets — the panel's credential in either spelling, its login flight,
    its visitor mark, or ANY preview's key (matched by prefix: every unit has its own name)."""
    from beeverforge import preview
    from beeverforge.identity.base import SECURE_TOKEN_COOKIE, TOKEN_COOKIE
    from beeverforge.identity.oidc import FLIGHT_COOKIE

    name = (name or "").strip()
    return (name in {TOKEN_COOKIE, SECURE_TOKEN_COOKIE, FLIGHT_COOKIE, "beeverforge_visitor"}
            or name.startswith(preview.COOKIE_PREFIX))


def _without_our_cookies(header: str) -> str:
    """The request's Cookie header minus every cookie of the platform's — the application being
    previewed is agent-written code, and none of them is its business."""
    keep = [c for c in (header or "").split(";") if c.strip() and not _is_ours(c.split("=", 1)[0])]
    return ";".join(keep).strip()


def _a_cookie_a_preview_may_set(set_cookie: str) -> bool:
    """Whether one `Set-Cookie` from the application may reach the browser.

    THE OTHER DIRECTION OF D7. The panel's cookie never travels TO a preview; a preview must not
    write one that travels to the PANEL either. A cookie with a `Domain` is sent to every host
    under it — the panel's too, whenever the two share a parent, as `preview.localhost` and
    `localhost` do — and one named like a cookie of ours sits beside the real one. So a preview
    keeps its host-only cookies, which is what an application with a login needs, and loses any
    that name a domain or a cookie of the platform's. A script can still write one through
    `document.cookie`; the panel refusing a credential cookie that arrives twice, and `__Host-`
    over TLS (#271), are the halves that answer that."""
    name, _, rest = (set_cookie or "").partition("=")
    attrs = [a.split("=", 1)[0].strip().lower() for a in rest.split(";")[1:]]
    return not _is_ours(name) and "domain" not in attrs


def _is_secure(request) -> bool:
    """Whether the browser reached this over TLS — directly, or through a terminator that says so.
    A socket's handshake asks too (`wss`), and a caller that hands over no URL at all is not TLS."""
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    scheme = proto or str(getattr(getattr(request, "url", None), "scheme", "") or "")
    return scheme in ("https", "wss")


def _door_after(request: Request, record, host, *, secure: bool) -> str:
    """Where the enter door sends the browser once this host has its cookie: the next exposed
    service's door, so one click opens every service of the unit (each host needs a cookie of its
    own), and at the end the page the button was for.

    EVERY HOP IS DERIVED, NONE IS READ: `preview.next_door` only selects among the services the
    RECORD lists, and the host is built from the record's project, this unit and that service on
    the preview domain — so a `next` naming another unit, another project or a URL is a door with
    no `next` at all. The key travels with the chain because each door checks it again for this
    unit; it is the link's own key, which lives minutes."""
    from beeverforge import preview

    service, nxt, to = preview.next_door(record, host.service,
                                         next_=request.query_params.get("next", ""),
                                         to=request.query_params.get("to", ""))
    if service == host.service and not nxt and not to:
        return "/"
    port = request.headers.get("host", "").rpartition(":")[2]
    target = preview.url_for(preview.host_label(record.project, host.unit, service),
                             scheme="https" if secure else "http",
                             preview_domain=preview.domain(),
                             port=int(port) if port.isdigit() else None, path="/")
    if not nxt and not to:
        return target
    query = {"t": request.query_params.get("t", ""), **({"next": nxt} if nxt else {}), "to": to}
    return f"{target.rstrip('/')}{preview.ENTER_PATH}?{urlencode(query)}"


async def _serve_preview(request: Request, host):
    import httpx

    from beeverforge import preview

    projects = await asyncio.to_thread(lambda: ProjectRegistry().list())
    found = await asyncio.to_thread(lambda: preview.serving(host, projects))
    if found is None:
        return _preview_page(404, "This preview is not running",
                             "It may have ended when its pull request merged or closed, or when "
                             "its time was up. Open the card on the panel to see its state.")
    record, port = found
    presented = _credential_of(request)
    if presented:
        door = await asyncio.to_thread(_admission, presented)
        if door.subject is not None:
            projects = _projects_of(door.subject)
            if projects is not None and record.project not in projects:
                return _preview_page(404, "This preview is not running",
                                     "It may have ended when its pull request merged or closed, "
                                     "or when its time was up. Open the card on the panel to see "
                                     "its state.")
    secure = _is_secure(request)
    cookie = preview.cookie_name(record.project, host.unit)
    if request.url.path == preview.ENTER_PATH:
        if not preview.admits(request.query_params.get("t", ""), project=record.project,
                              token=host.unit):
            return _preview_page(403, "This link has expired",
                                 "Open the preview again from the card on the panel.")
        # THE LINK'S KEY LIVES MINUTES, THE COOKIE AS LONG AS THE PREVIEW: a URL is kept by access
        # logs and browser history, so the cookie carries a fresh key of its own.
        kept = preview.mint(record.project, host.unit, expires=record.expires_at)
        response = RedirectResponse(_door_after(request, record, host, secure=secure),
                                    status_code=303, headers=_NO_CACHE)
        response.set_cookie(cookie, kept, httponly=True, samesite="lax", secure=secure, path="/",
                            max_age=max(1, record.expires_at - int(time.time())))
        return response
    if not preview.admits(request.cookies.get(cookie, ""), project=record.project,
                          token=host.unit):
        return _preview_page(401, "Open this preview from the panel",
                             "A preview is opened from its card on the panel, which lets you in "
                             "for as long as the preview is up.")
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP
               and k.lower() not in ("cookie", "authorization")}
    kept = _without_our_cookies(request.headers.get("cookie", ""))
    if kept:
        headers["cookie"] = kept
    headers["x-forwarded-host"] = request.headers.get("host", "")
    headers["x-forwarded-proto"] = "https" if secure else "http"
    # THE TARGET IS DERIVED FROM THE NAME THE PERSON OPENED — the service's alias on its unit's
    # edge network, or on one machine the loopback port that name derives — never read from a
    # record (D7). Asked only AFTER the key: on one machine the port is a door anyone there can
    # open, and this router is not one more way through it without the key.
    upstream_base = preview.upstream(host, port)
    if upstream_base is None:
        return _preview_page(502, f"{host.service} cannot be reached",
                             "This deployment reaches previews on this machine's loopback and "
                             "names no ports for them (BEEVERFORGE_PREVIEW_PORTS).")
    target = f"{upstream_base}{request.url.path}"
    if request.url.query:
        target += f"?{request.url.query}"
    # A WHOLE RESPONSE, NOT A STREAM. The panel builds a streaming response in exactly one place,
    # the seam that re-asks the gate while it stays open (#208), and a proxy is not a second one.
    # The UPSTREAM is still read as a stream, so the cap below is what stops the read: a preview
    # runs a change nobody has reviewed yet, and one answering 2 GB must not be held in the
    # worker's memory before it is declined.
    async with httpx.AsyncClient(timeout=httpx.Timeout(_upstream_timeout(projects, record),
                                                       connect=5.0),
                                 follow_redirects=False) as client:
        try:
            upstream = await client.send(
                client.build_request(request.method, target, headers=headers,
                                     content=await request.body()),
                stream=True)
            try:
                body = await _read_at_most(upstream, _PREVIEW_BODY_CAP)
            finally:
                await upstream.aclose()
        except httpx.TimeoutException:
            return _preview_page(504, f"{host.service} is still starting",
                                 "It did not answer in time — a first page can take minutes to "
                                 "build. Try again in a moment.")
        except httpx.HTTPError as exc:
            log.info("preview %s did not answer (%s)", host.label, exc)
            if not await asyncio.to_thread(_resolves, upstream_base):
                # THE PANEL IS NOT ON THE UNIT'S NETWORK (#446): the service's alias resolves only
                # there, so a name that does not resolve is the panel's absence, not the
                # application's silence — the page used to blame the application for it.
                edge = preview.edge_network(record.project, host.unit)
                return _preview_page(502, f"{host.service} cannot be reached from the panel",
                                     f"The panel is not on this preview's network (`{edge}`) — "
                                     "it leaves it whenever its container is recreated, and the "
                                     "factory puts it back on its next look at the preview, "
                                     "within a minute. Try again in a moment.")
            return _preview_page(502, f"{host.service} is not answering",
                                 f"Is it listening on 0.0.0.0:{port}? It may also have stopped; "
                                 "the card on the panel shows its logs and says if it ended.")
    if body is None:
        return _preview_page(502, "This response is too large for a preview",
                             f"The application answered with more than "
                             f"{_PREVIEW_BODY_CAP // (1024 * 1024)} MB.")
    # The body is DECODED, so the encoding and the length the upstream declared no longer hold.
    # THE HEADERS GO BACK AS THE BYTES THEY CAME AS. httpx decodes a header it can read as UTF-8
    # into characters latin-1 cannot hold again — a download named `請求書.pdf` is an ordinary
    # thing for an application to send — so re-encoding its decoded form raised, past every
    # handler, into a 500 from the panel. latin-1 maps each byte to one character and back, so
    # the checks below read the value and the browser receives exactly what the application sent.
    out = []
    for raw_k, raw_v in upstream.headers.raw:
        k, v = raw_k.decode("latin-1"), raw_v.decode("latin-1")
        low = k.lower()
        if low in _HOP or low == "content-encoding":
            continue
        if low == "set-cookie" and not _a_cookie_a_preview_may_set(v):
            continue
        if low == "location" and v.startswith(upstream_base):
            # a redirect that names the alias the router reached is rewritten to the preview's own
            # address; every other `Location` is the application's business
            v = f"{'https' if secure else 'http'}://{request.headers.get('host', '')}" + \
                v[len(upstream_base):]
        out.append((k, v))
    response = Response(content=body, status_code=upstream.status_code)
    response.raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in out]
    response.headers["content-length"] = str(len(body))
    return response


def _resolves(base_url: str) -> bool:
    """Whether the host of `base_url` resolves from here — False only when the name itself is
    unknown (#446). Any other answer, an error included, is True: this only tells a missing
    network from a silent application, and must never invent the first."""
    import socket
    from urllib.parse import urlsplit

    name = urlsplit(base_url).hostname or ""
    if not name:
        return True
    try:
        socket.getaddrinfo(name, None)
    except socket.gaierror:
        return False
    except OSError:
        return True
    return True


async def _read_at_most(upstream, cap: int) -> bytes | None:
    """The decoded body, or None as soon as it passes `cap` — the rest is never read."""
    body = bytearray()
    async for chunk in upstream.aiter_bytes():
        body += chunk
        if len(body) > cap:
            return None
    return bytes(body)


@app.middleware("http")
async def _preview_router(request: Request, call_next):
    """Route a preview host to its preview; everything else to the panel, untouched."""
    from beeverforge import preview

    dom = preview.domain()
    if dom and preview.under_domain(request.headers.get("host", ""), dom):
        host = preview.host_of(request.headers.get("host", ""), dom)
        if host is None:
            # UNDER THE PREVIEW DOMAIN, THE PANEL IS NEVER SERVED — not even for a host that names
            # no preview. Serving the panel on a host a preview's scripts share a site with would
            # give them a page of the panel to frame.
            return _preview_page(404, "No such preview", "This address names no preview.")
        return await _serve_preview(request, host)
    response = await call_next(request)
    # THE PANEL IS NEVER FRAMED. Its buttons merge pull requests and release to production, and a
    # preview is a page on a sibling host running code nobody reviewed yet: cross-origin it cannot
    # read the panel, but it could lay it under its own page and steer a click.
    response.headers.setdefault("content-security-policy", "frame-ancestors 'none'")
    response.headers.setdefault("x-frame-options", "DENY")
    return response


def _proposal_said(record, project: str) -> dict:
    """`{proposal_url, why}` for a card whose base declares no shape — the forge asked now. An
    unreadable registry or forge falls back to what the record carries, said as it is."""
    from beeverforge.onboarding.preview_propose import proposal_said

    try:
        found = ProjectRegistry().get(project)
    except Exception as exc:  # noqa: BLE001 — a card must never take the panel down
        log.info("preview: could not read %s from the registry (%s)", project, exc)
        found = project
    return proposal_said(record, found) or {}


async def preview_link(project: str, unit: str, request: Request):
    """One unit's preview as the panel shows it, and the way into it, for somebody the panel
    already let in (ADR-0050; the design on #265, §5.5).

    `{state, live, services: [{name, url, from_change, health}], images, base_moved, notes,
    missing, stale, proposal_url, why, log_dir, expires_at, commits, can_start, ...}`. Each URL is
    on the service's own host and carries a key that opens this unit only, for minutes — never the
    panel's credential, which a preview's scripts must not be able to read — and CHAINS through
    every other exposed service's door first, so one click opens them all. The service NOT from
    the change comes first: the screens a person opens are usually the part the change did not
    touch.

    `can_start` and `stale` ARE JUDGED HERE, NOT READ: from the deployment (a runtime named) and
    the forge (an open pull request of the unit, the head it points at now), asked at most once a
    minute per unit (`preview/demand.py`). What the job wrote when it offered the preview is never
    the answer — the moment a person merges what was missing, the card can start one."""
    from beeverforge import preview
    from beeverforge.contracts.project import PreviewPolicy
    from beeverforge.preview import demand
    from beeverforge.runtime.temporal.io import default_preview_runtime

    unit = (unit or "").lower()
    if not preview.UNIT_RE.fullmatch(unit):
        return {"state": "", "live": False, "can_start": False,
                "why": "a preview is addressed by a card number or a requirement (req0012)"}
    dom = preview.domain()
    if not dom:
        # A DEPLOYMENT THAT RUNS NO PREVIEW SAYS THAT FIRST: on one machine the domain is one of
        # the four lines left commented until a person opts in, and "the domain is not set" would
        # hide the sentence that tells them how (§7.2).
        return {"state": "", "live": False, "can_start": False,
                "why": demand.why_not_here(default_preview_runtime(), required=False)
                or "previews are not exposed on this deployment "
                   "(BEEVERFORGE_PREVIEW_DOMAIN is not set)"}
    try:
        registered = await asyncio.to_thread(lambda: ProjectRegistry().list())
        # A CARD OF A REQUIREMENT IS PREVIEWED AS THE REQUIREMENT (D1): the record says which.
        card = unit
        unit = await asyncio.to_thread(lambda: preview.unit_of_card(project, card))
        found = await asyncio.to_thread(lambda: preview.latest(project, unit))
    except Exception as exc:  # noqa: BLE001 — an unreadable store is said, not a 500
        return {"state": "", "live": False, "can_start": False,
                "why": f"the preview records could not be read ({str(exc)[:120]})"}
    owner = next((p for p in registered if getattr(p, "name", None) == project), None)
    if owner is None:
        return {"state": "", "live": False, "can_start": False,
                "why": f"there is no project called {project!r} on this deployment"}
    if found is not None and found.project != project:
        found = None  # a record that names another project is none of this one's
    policy = getattr(owner, "preview", None) or PreviewPolicy()
    forge = await asyncio.to_thread(lambda: demand.forge_state(owner, unit, found))
    judged = demand.judge(found, kind=default_preview_runtime(), forge=forge,
                          required=bool(getattr(policy, "required", False)))
    from beeverforge.actions.catalog import _a_product_admin
    from beeverforge.preview import live as pv_live
    from beeverforge.preview.own import short as own_short

    language = getattr(owner, "language", None)
    body = {"unit": unit, "state": found.state if found else "", "live": False, "services": [],
            # WHAT STATE, IN THE PERSON'S WORDS, AND WHEN (#404). The card redrew a start before
            # the record moved and never said a failure as one: `headline` is the first line the
            # card draws, in the project's language; `started_at` is how the page tells the start
            # it asked for from the last one; `starting` is the line it draws while it waits.
            "headline": pv_live.headline(found, can_start=judged.can_start, language=language),
            "starting": pv_live.headline(
                preview.Preview(project=project, unit=unit, state=preview.STARTING),
                can_start=False, language=language),
            "started_at": found.started_at if found else 0,
            "ended_at": found.ended_at if found else 0,
            "link": "",
            "images": dict(found.images) if found else {},
            "base_moved": dict(found.base_moved) if found else {},
            "notes": list(found.notes) if found else [],
            "missing": list(found.missing) if found else [],
            "stale": judged.stale,
            "proposal_url": found.proposal_url if found else "",
            "log_dir": found.log_dir if found else "",
            "expires_at": found.expires_at if found else 0,
            "commits": dict(found.commits) if found else {},
            "cards": list(found.cards) if found else [],
            "pr_urls": list(found.pr_urls) if found else [],
            "started_by": found.started_by if found else "",
            "who": pv_live.started_by_said(found, language),
            "can_start": judged.can_start,
            # THE CHANGE'S OWN SHAPE (#348): its digest when the change edits the shape, which shape
            # ran, and whether this viewer may allow the change's — a product admin, and only
            # while the base's is the one running
            "own_shape": own_short(found.own_shape) if found else "",
            "shape_from": found.shape_from if found else "base",
            "can_allow_shape": bool(found and found.own_shape and found.shape_from != "change"
                                    and _a_product_admin(owner, _actor(request)))}
    if found is not None and found.shape and not found.live:
        # THE BASE DECLARES NO SHAPE (#265 slice 4): which proposal is open is the forge's answer
        # NOW — a person merges it after the job wrote this record — so the sentence naming it is
        # computed here, per read (cached a minute), never taken from the record.
        body.update(await asyncio.to_thread(lambda: _proposal_said(found, project)))
        body["can_start"] = False  # nothing declares how it runs until that proposal merges
        return body
    if found is None or not found.live or found.expired():
        if found is not None and found.state in (preview.FAILED, preview.ENDED):
            said = found.why
        elif found is not None and found.live:
            said = "its time was up"
        elif found is not None and found.state == preview.STARTING:
            said = ""
        else:
            said = judged.why
        if not said and found is None and not judged.can_start:
            said = "no preview of this card yet"
        body["why"] = said
        return body
    expires = min(int(time.time()) + preview.LINK_TTL_SECONDS, found.expires_at)
    try:
        key = preview.mint(found.project, unit, expires=expires)
    except RuntimeError as exc:
        # A PREVIEW KEY THE CREDENTIAL STORE REFUSES SIGNS NO LINK (#822), and the card says so in
        # the store's own sentence — the key's name and why, a path at most, never a value — the
        # way it says every other reason a preview cannot be opened. The caller is one the panel
        # already let in.
        log.error("no preview link for %s/%s: %s", found.project, unit, exc)
        body["live"] = False
        body["why"] = str(exc)
        return body
    scheme = "https" if _is_secure(request) else "http"
    body["live"] = True
    body["why"] = ""
    body["link"] = pv_live.route(project, card)

    def door(svc: str) -> str:
        query = {"t": key}
        nxt = preview.first_hop(found, svc)
        if nxt:
            query.update({"next": nxt, "to": svc})
        return preview.url_for(preview.host_label(found.project, unit, svc), scheme=scheme,
                               preview_domain=dom, port=request.url.port,
                               path=f"{preview.ENTER_PATH}?{urlencode(query)}")

    body["services"] = [{
        "name": svc,
        "url": door(svc),
        "from_change": bool(found.from_change.get(svc)),
        "health": found.health.get(svc, ""),
    } for svc in found.ordered()]
    return body


class _Refusal(NamedTuple):
    """The gate's "no": the status and the body a request is answered with."""

    status: int
    body: dict


def _credential_of(request) -> str:
    """What a request presents: a Bearer header (fetch), else the same-origin cookie, else
    `?token=` — the last because EventSource cannot set headers. "" when it presents nothing.

    A WEBSOCKET IS ASKED THE SAME WAY, IN THE SAME ORDER. Starlette's `WebSocket` is an
    `HTTPConnection` like `Request` — `.headers`, `.cookies` and `.query_params` are the
    handshake's — so there is ONE answer to "what did this connection present". The socket
    used to read `?token=`, else the cookie, and never the header: measured on 2026-09-19, a
    Bearer credential every route accepts was refused the socket, and a wrong header in front of
    a good cookie (the gate's 401) was let in. A browser cannot set a header on a WebSocket; a
    customer's own dashboard, server side, sets nothing else."""
    auth = request.headers.get("authorization", "")
    return (
        auth[7:] if auth.startswith("Bearer ")
        else (_one_credential_cookie(request)
              or request.query_params.get("token") or "")
    )


def _credential_cookie_name(request) -> str:
    """Which spelling of the credential cookie this request's panel uses: `__Host-` over TLS
    (#271), the plain name on plain http, where the prefix cannot be set."""
    from beeverforge.identity.base import SECURE_TOKEN_COOKIE, TOKEN_COOKIE

    return SECURE_TOKEN_COOKIE if _is_secure(request) else TOKEN_COOKIE


def _one_credential_cookie(request) -> str:
    """The credential cookie — in THIS panel's spelling, and only when the browser sent exactly
    ONE. Two is nobody's.

    A cookie of the same name set by a sibling host with a `Domain` (a preview's host is exactly
    such a host, ADR-0050 D7) arrives beside the real one, and the parse is last-wins: the panel
    would act as whoever the sibling chose. The browser does not say which cookie came from where,
    so an ambiguous credential is refused rather than guessed; a fetch still carries its Bearer
    header, which is how the page authenticates every call.

    OVER TLS ONLY `__Host-` COUNTS (#271). No sibling can set a `__Host-` cookie — browsers refuse
    one with a `Domain` — so there the plain name is ignored outright, and a planted plain cookie
    cannot sign in a browser that holds none."""
    name = _credential_cookie_name(request)
    raw = request.headers.get("cookie")
    if raw is None:
        # no header to count — a caller that hands over parsed cookies only; nothing is ambiguous
        return request.cookies.get(name, "") or ""
    seen = sum(1 for part in raw.split(";") if part.split("=", 1)[0].strip() == name)
    return request.cookies.get(name, "") if seen == 1 else ""


def _set_credential_cookie(response, request, token: str, *, max_age: int) -> None:
    """The credential cookie, in the spelling `_one_credential_cookie` will read back. NOT
    HttpOnly, deliberately: the page reads it once into localStorage and sends it as a Bearer
    header from then on, which is how every mutating route authenticates."""
    secure = _is_secure(request)
    response.set_cookie(_credential_cookie_name(request), token, max_age=max(1, max_age),
                        samesite="lax", secure=secure, path="/")


def _clear_credential_cookies(response) -> None:
    """Both spellings: a browser that moved between http and https may hold either."""
    from beeverforge.identity.base import SECURE_TOKEN_COOKIE, TOKEN_COOKIE

    response.delete_cookie(TOKEN_COOKIE, path="/")
    response.delete_cookie(SECURE_TOKEN_COOKIE, path="/", secure=True)


# ── WHAT A CONFINED CREDENTIAL MAY REACH, CLASSED ROUTE BY ROUTE ─────────────────────────────────
# One table classes every gated route; the guard fails for a route without a class.
ROUTE_NAMES_PROJECT = "names_project"
ROUTE_FILTERED_LIST = "filtered_list"
ROUTE_WHOLE_DEPLOYMENT_FIGURE = "whole_deployment_figure"
ROUTE_FILTERED_FIGURE = "filtered_figure"
ROUTE_FILTERED_STREAM = "filtered_stream"
ROUTE_STREAM_OR_SOCKET = "stream_or_socket"  # closed to a confined caller
ROUTE_NAMES_PROJECT_IN_FRAME = "names_project_in_frame"
ROUTE_NO_PROJECT_DATA = "no_project_data"
_WHOLE_DEPLOYMENT = ("this credential is confined to some projects, and this read covers the whole "
                     "deployment - nothing was shown. Ask somebody with an unconfined credential.")
_UNREADABLE = ("the registry could not be read, so this request was refused and nothing was "
               "shown - try again once the registry answers.")


def _v1(path: str) -> str:
    return "/api/v1" + path.removeprefix("/api")


def _route_classes() -> dict[tuple[str, str], str]:
    table: dict[tuple[str, str], str] = {}

    def _classes(cls: str, *routes: tuple[str, str]) -> None:
        for key in routes:
            assert key not in table, key
            table[key] = cls

    for method, path in (
        ("GET", "/api/floor/{project}"), ("GET", "/api/board/{project}"),
        ("GET", "/api/loops/{project}"), ("GET", "/api/messages/{project}"),
        ("GET", "/api/promote/{project}/{issue}"), ("GET", "/api/jobs/{project}/{issue}/detail"),
        ("GET", "/api/product/{project}/attachments"), ("GET", "/api/product/{project}/system"),
        ("GET", "/api/product/{project}/documents"), ("GET", "/api/product/{project}/search"),
        ("GET", "/api/preview/{project}/{unit}"),
    ):
        _classes(ROUTE_NAMES_PROJECT, (method, path), ("GET", _v1(path)))
    _classes(ROUTE_NAMES_PROJECT,
             ("POST", "/api/projects/{name}/enabled"), ("POST", "/api/projects/{name}/rounds"),
             ("GET", "/api/projects/{name}/memory"), ("POST", "/api/projects/{name}/memory"),
             ("POST", "/api/messages/{project}/answer"),
             ("POST", "/api/messages/{project}/suggestion"),
             ("GET", "/api/jobs/{project}/{issue}/events"),
             ("GET", "/api/jobs/{project}/{issue}/stream"),
             ("POST", "/api/promote/{project}/{issue}"), ("POST", "/api/projects/{project}/scan"),
             ("POST", "/api/temporal/approve/{project}/{issue}"),
             ("POST", "/api/temporal/act/{project}/{issue}"),
             ("POST", "/api/product/{project}/attachments"),
             ("POST", "/api/product/{project}/handoff"),
             ("GET", "/api/product/{project}/attachments/{ident}"),
             ("GET", "/api/product/{project}/documents/file/{path:path}"),
             ("POST", "/api/preview/{project}/{unit}/start"),
             ("POST", "/api/preview/{project}/{unit}/stop"),
             ("POST", "/api/preview/{project}/{unit}/rebuild"),
             ("POST", "/api/preview/{project}/{unit}/own_shape"),
             ("GET", "/api/factory/{project}"),
             ("GET", "/api/v1/card/{project}/{issue}/requester"),
             ("GET", "/api/v1/cards/{project}/{ref}"),
             ("GET", "/api/v1/cards/{project}/{ref}/comments"),
             ("GET", "/api/v1/tasks/{project}"),
             ("GET", "/api/v1/tasks/{project}/{ref}"),
             ("GET", _v1("/api/product/{project}/guidelines")),
             ("GET", _v1("/api/may")))
    for path in ("/api/projects", "/api/product/projects", "/api/jobs", "/api/attention",
                 "/api/inbox", "/api/decisions", "/api/coordinator/messages",
                 "/api/temporal/jobs", "/api/audit"):
        _classes(ROUTE_FILTERED_LIST, ("GET", path), ("GET", _v1(path)))
    _classes(ROUTE_WHOLE_DEPLOYMENT_FIGURE, ("GET", factory_health.PATH))
    _classes(ROUTE_FILTERED_FIGURE, ("GET", "/api/floor"), ("GET", _v1("/api/floor")),
             ("GET", "/api/budget"), ("GET", _v1("/api/budget")),
             ("GET", "/api/metrics"), ("GET", _v1("/api/metrics")))
    _classes(ROUTE_FILTERED_STREAM, ("GET", "/api/temporal/stream"))
    _classes(ROUTE_STREAM_OR_SOCKET, ("GET", "/api/v1/events"))
    _classes(ROUTE_NAMES_PROJECT_IN_FRAME, ("WS", "/api/stream"), ("WS", "/api/product/stream"))
    _classes(ROUTE_NO_PROJECT_DATA, ("GET", "/api/whoami"), ("GET", _v1("/api/whoami")),
             ("GET", "/api/actions"), ("GET", _v1("/api/actions")),
             ("GET", "/api/address"), ("GET", _v1("/api/address")),
             ("GET", "/api/v1/vocabulary"), ("GET", health.VERSION_PATH),
             ("POST", "/api/act/{name}"), ("POST", "/api/projects"),
             ("POST", "/api/jobs"), ("POST", "/api/temporal/jobs"),
             ("POST", "/api/product/handoff/check"))
    return table


_ROUTE_CLASSES: dict[tuple[str, str], str] = _route_classes()


def _matched_route(path: str, method: str = "GET"):
    partial = (None, {})
    for route in app.routes:
        matches = getattr(route, "matches", None)
        if matches is None:
            continue
        if isinstance(route, WebSocketRoute):
            match, child = matches({"type": "websocket", "path": path, "root_path": ""})
        else:
            match, child = matches({"type": "http", "path": path, "method": method,
                                    "root_path": ""})
        # as the router chooses: the first full match, else the first partial one
        if match == Match.FULL:
            return route, dict(child.get("path_params") or {})
        if match != Match.NONE and partial[0] is None:
            partial = route, dict(child.get("path_params") or {})
    return partial


def _actor_named(subject) -> str:
    who = getattr(subject, "display", "") or getattr(subject, "id", "") or "anonymous"
    via = getattr(subject, "via", "") or ""
    return f"{who} (via {via})" if via else who


def _confined_refusal(template: str, subject, status: int, body: str | dict,
                      method: str = "GET") -> _Refusal:
    api_log.warning("confined route=%s by=%s status=%d", template, _actor_named(subject), status)
    if method not in ("GET", "HEAD", "WS"):
        # a refused write leaves its audit row too (#43). It names the route and never the project,
        # so the row is the same whether the project is registered or not. The gate is asked off
        # the event loop, so the store is written here
        by = actions.Actor(id=str(getattr(subject, "id", "") or ""),
                           display=str(getattr(subject, "display", "") or ""), via="panel",
                           subject=subject, projects=_projects_of(subject))
        actions.audit(f"{method} {template}", by=by, project="", outcome=actions.refused(
            actions.NOT_FOUND, "outside the confinement", reason=actions.NO_SUCH_PROJECT))
    if isinstance(body, str):
        body = {"detail": body, **({"code": "confined"} if status == 403 else {})}
    return _Refusal(status, body)


def _named_project_refusal(template: str, subject, projects: frozenset[str], project: str,
                           *, method: str = "GET", body: dict | None = None) -> _Refusal | None:
    """The gate's answer for a project named by a confined caller (path, query or frame)."""
    unknown = body or {"detail": actions.no_project_sentence(project)}
    if project not in projects:
        return _confined_refusal(template, subject, 404, unknown, method)
    try:
        registered = {p.name for p in ProjectRegistry().list()}
    except Exception as exc:  # noqa: BLE001 - an unreadable registry refuses, never unconfines
        log.warning("the registry could not be read for a confined project path (%s); refused",
                    type(exc).__name__)
        return _Refusal(503, {"detail": _UNREADABLE})
    if project not in registered:
        return _confined_refusal(template, subject, 404, unknown, method)
    return None


def _confined_answer(template: str, params: dict, query: str, key_method: str,
                     subject, projects: frozenset[str]) -> _Refusal | None:
    cls = _ROUTE_CLASSES.get((key_method, template))
    if cls == ROUTE_NO_PROJECT_DATA:
        return None
    # a route the table does not class is closed, as a figure is
    if cls in (None, ROUTE_WHOLE_DEPLOYMENT_FIGURE, ROUTE_STREAM_OR_SOCKET):
        return _confined_refusal(template, subject, 403, _WHOLE_DEPLOYMENT)
    if cls in (ROUTE_FILTERED_LIST, ROUTE_FILTERED_FIGURE, ROUTE_FILTERED_STREAM):
        try:
            ProjectRegistry().list()
        except Exception as exc:  # noqa: BLE001 - an unreadable registry refuses, never unfilters
            log.warning("the registry could not be read for a confined list (%s); refused",
                        type(exc).__name__)
            what = "list" if cls == ROUTE_FILTERED_LIST else "request"
            return _Refusal(503, {"detail": _UNREADABLE.replace("request", what)})
        if cls == ROUTE_FILTERED_LIST:
            return None
    if cls == ROUTE_FILTERED_STREAM:
        return None
    may = template == API_V1 + "/may"
    queried = [str(value or "").strip()
               for key, value in parse_qsl(query, keep_blank_values=True) if key == "project"]
    if "project" in params:
        read = str(params.get("project") or "").strip()
    elif template.startswith("/api/projects/") and "name" in params:
        read = str(params.get("name") or "").strip()
    else:
        read = queried[-1] if queried else ""  # the route reads the last value, an empty one too
    # any project named beside the one the route reads must be inside the confinement too
    outside = [value for value in (read, *queried) if value and value not in projects]
    project = outside[0] if outside else read
    if not project:
        # a figure or a socket with no project answers its projects only, and `may` answers with
        # every row refused by `admit`
        if may or cls in (ROUTE_FILTERED_FIGURE, ROUTE_NAMES_PROJECT_IN_FRAME):
            return None
        return _confined_refusal(template, subject, 403, _WHOLE_DEPLOYMENT, key_method)
    return _named_project_refusal(template, subject, projects, project, method=key_method,
                                  body=_no_such_project_body(project) if may else None)


def _out_of_area(scopes, wanted: str) -> str:
    """What the gate says to a credential whose areas do not hold the route's."""
    return (f"this credential is scoped to {', '.join(sorted(scopes)) or 'nothing'} and that is "
            f"part of the {wanted}.")


def _gate_verdict(path: str, credential: str, query: str = "",
                  method: str = "GET", facts: dict | None = None) -> _Refusal | None:
    """WHO IS THIS, AND MAY THEY READ THAT — the HTTP gate's whole decision, in one function.

    None when `credential` opens `path`; otherwise the refusal a request is answered with. This
    lived inline in `_panel_gate`, which was enough while a request was the only thing that needed
    the answer. A stream needs it AGAIN, minutes after the middleware has returned (#208: one
    opened before `/auth/logout` went on pushing every running job to a browser that had signed
    out), and the socket had already written its own copy by hand and checked half of what it
    copied (#145). Two copies of an authorization rule is how they drift, so what is asked again
    is this, never a third copy: the middleware, the socket's handshake and `_CredentialWatch`
    all ask it, through `_ask_the_gate`.

    WHO is `_admission`'s answer — the one decision every door renders, and the reason a 503 here
    can be either of that function's two. What this adds is the half only the HTTP gate has: which
    area the PATH belongs to, and the status and body each refusal is answered with.

    SYNCHRONOUS, AND IT MAY WAIT — `_admission` folds the people store for a session token, and a
    row may go further than that. So nothing on the event loop calls it directly; see
    `_ask_the_gate` for what that was measured to cost, and what it cost not to.

    `query` is the request's query string, which only the product owner's board read asks
    (`_the_product_owners_board`); a stream and the socket ask with none."""
    if not _gated(path):
        return None
    door = _admission(credential)
    if door.unavailable:
        return _Refusal(503, {"detail": door.unavailable})
    if door.open:
        if facts is not None:
            facts["subject"] = None
            facts["projects"] = None
        return None
    subject = door.subject
    if subject is None:
        return _Refusal(401, _unauthorized(door.provider))
    if _only_a_producer(subject) and not _PRODUCER_PATHS.match(path):
        log.warning("DENIED_PRODUCER %s %s", method, path)
        return _Refusal(403, {"detail": "this credential hands a product to the deployment and "
                                        "reads nothing else of it."})
    scopes = _scopes_of(subject)
    wanted = _scope_of_path(path)
    if scopes is not None and wanted is not None and wanted not in scopes:
        # the product owner's board is let through the AREA check only: a confinement still
        # applies to it, below
        opened = (_the_product_owners_board(path, scopes, query)
                  or _a_product_operators_door(path, method, subject))
        if opened is None or isinstance(opened, str):
            # the cause that could not be read: the registry, or a grant source (`_operated_by`)
            said = opened or (_UNREADABLE if method in ("GET", "HEAD") else
                              _UNREADABLE.replace("was shown", "was done"))
            return _Refusal(503, {"detail": said})
        if not opened:
            log.warning("DENIED_SCOPE_READ %s (%s) for a credential scoped to %s",
                        path, wanted, ", ".join(sorted(scopes)) or "nothing")
            return _Refusal(403, {"detail": _out_of_area(scopes, wanted)})
    projects = _projects_of(subject)
    if facts is not None:
        facts["subject"] = subject
        facts["projects"] = projects
    if projects is not None:
        route, matched = _matched_route(path, method)
        template = str(getattr(route, "path", "") or path)
        key_method = "WS" if isinstance(route, WebSocketRoute) else method
        refused = _confined_answer(template, matched, query, key_method, subject, projects)
        if refused is not None:
            return refused
    return None


#: Everything a credential that only produces reaches over HTTP (#263): the four handoff verbs and
#: who it is. Its area is the product's, and the product's reads are not a producer's.
_PRODUCER_PATHS = re.compile(
    r"^/api/(?:(?:v1/)?whoami|act/product_handoff_(?:discover|check|submit|status)"
    r"|product/handoff/check|product/[^/]+/handoff)$")


def _only_a_producer(subject) -> bool:
    from beeverforge.policy import authz
    from beeverforge.policy.vocabulary import PRODUCER

    return authz.roles_of(subject, env=os.environ) == {PRODUCER}


#: What a door says when it cannot check anybody. Two causes, one posture — CLOSED — and neither
#: sentence carries the cause: it goes to a caller nobody has identified, and the cause (a
#: variable's name, a file's path) is in the log line beside it.
IDENTITY_UNAVAILABLE = "identity provider unavailable"
PEOPLE_UNAVAILABLE = ("identity provider unavailable: the people registered on this deployment "
                      "cannot be read right now, so nobody can be checked — the panel's log says "
                      "why, and this clears by itself when the store answers again")


@dataclass(frozen=True)
class _Admission:
    """What the door decided about ONE credential — decided once, rendered by each transport."""

    provider: object = None
    #: who, when the provider named somebody (`UNKNOWN` for a shared token); None = nobody
    subject: object = None
    #: nothing is configured: the local-development posture, every request permitted
    open: bool = False
    #: the door cannot check anybody — 503 / close 1011. Never open, and never "unauthorized"
    unavailable: str = ""


def _admission(credential: str) -> _Admission:
    """THE ONE DECISION EVERY DOOR RENDERS — the HTTP gate, `require_auth` and the socket.

    Three doors each spelled this sequence by hand, and this file's history is the list of times
    one copy learned something the others did not (C-26: the middleware; #145: the socket's
    scope). So the fourth thing a door has to know lives here, once:

    A PROVIDER THAT COULD NOT LOOK IS NOT A PROVIDER THAT FOUND NOBODY. The local row reads the
    people registered by invitation to say whether the door is open at all and whose session a
    token is. When that store cannot be read it says so (`unavailable()`), and the answer is
    "cannot check" — 503, by name — for everybody it could not resolve: never open, and not 401
    either, because "unauthorized" sends a signed-in person to sign in again against a store
    that cannot record it, and clears the session that would have worked a minute later. A
    credential the provider DID resolve without the store (an environment token) is admitted as
    ever — one working door is how the operator gets in to see what is wrong.

    Asked by `getattr`, and only a non-empty `str` counts: a row that never declared it keeps
    the behaviour it had, and a test double that answers everything has declared nothing."""
    from beeverforge.identity import build_identity

    try:
        provider = build_identity()
    except ValueError as exc:
        # a deployment naming a provider this build lacks — or one it did not finish
        # configuring (#33: an `oidc` row with no issuer) — must fail CLOSED: "I cannot
        # check credentials" is not "let everyone in". The sentence is the provider's own, so
        # the log names the variable and not a guess.
        log.error("BEEVERFORGE_IDENTITY_UNKNOWN the configured identity provider cannot be "
                  "built — refusing every request rather than falling back to open: %s", exc)
        return _Admission(unavailable=IDENTITY_UNAVAILABLE)
    if getattr(provider, "open_to_everyone", lambda: False)():
        return _Admission(provider=provider, open=True)
    subject = provider.identify(credential=credential, via="panel")
    if subject is None:
        why = _why_unavailable(provider)
        if why:
            log.error("BEEVERFORGE_IDENTITY_UNAVAILABLE the identity provider could not check "
                      "this request — refusing it rather than reading \"could not look\" as "
                      "\"nobody is registered\": %s", why)
            return _Admission(provider=provider, unavailable=PEOPLE_UNAVAILABLE)
    return _Admission(provider=provider, subject=subject)


def _why_unavailable(provider) -> str:
    """The provider's own sentence when it answered WITHOUT a store it depends on, else `""`."""
    ask = getattr(provider, "unavailable", None)
    why = ask() if callable(ask) else ""
    return why.strip() if isinstance(why, str) else ""


def _gated(path: str) -> bool:
    """Whether the gate has anything to say about `path`. The login doors and the health checks are
    open by design: necessary without a credential."""
    return path.startswith("/api/")


async def _ask_the_gate(path: str, credential: str, query: str = "",
                        method: str = "GET", facts: dict | None = None) -> _Refusal | None:
    """`_gate_verdict`, for whoever is ON THE EVENT LOOP — which is everyone who asks it.

    THE ASK LEAVES THE LOOP, ALWAYS, AND THAT WAS DECIDED WITH NUMBERS (2026-09-19, this
    machine, Python 3.13). The middleware used to call the verdict inline, on the one loop that
    also serves both event streams, the socket and every other request:

    - what one ask costs, the real sqlite people store, 300 asks each: 0.021 ms for a token-map
      row (no store read); 0.32 ms on an open panel (`has_people` folds the store); 0.35 ms for
      a session with one person registered; 1.39 ms (p95 1.46) with forty people and three
      sessions each. A millisecond of stall per request — by itself, not worth a thread;
    - what the hop costs: `asyncio.to_thread` of nothing on an idle loop, 0.027 ms (p95 0.030).
      Under uvicorn on a real socket — the same process answering batches each way, turn about,
      on a machine that was busy: `GET /api/whoami` (forty people, three sessions each) 7.6 ms
      inline against 8.7 ms hopped one at a time, and 74 against 64 requests a second at sixteen
      at a time. So on a SATURATED box the hop is about a millisecond, and a tenth of the
      throughput, of a request that already costs eight — paid by the request that asks;
    - what NOT hopping costs is not bounded by sqlite. The people store reads through the
      metrics sink, which an add-on may put across a network; and the in-tree `oidc` row's
      `identify` fetches the issuer's discovery document and keys over HTTP, inline, with a
      five-second timeout — for ANY JWT-shaped credential, good or not, whenever its cache
      cannot answer. Measured under uvicorn against an issuer that takes one second: a
      stranger's `GET /api/whoami` took 1035 ms, and somebody else's `GET /` — the HTML
      shell, not gated at all — took 1024 ms behind it. After: 3 ms.

    So: a millisecond at worst on the request that asks, against a panel that ONE slow ask stops
    for everybody — every tab, every stream, the health check. A provider capability ("my lookup
    may block", asked with `getattr`) was weighed and rejected: the local row cannot know what its
    sink costs, a row that never heard of the question would have to be assumed to block anyway,
    and asking it means building the provider on the loop and splitting the verdict in two — for a
    saving that is invisible beside the request it sits in.
    WHAT WOULD CHANGE THIS: a hop measured at more than a fifth of the whole request on an idle
    box (it is 0.5% of one there), or an identity axis where no row can block — which would mean
    dropping the `oidc` row's inline fetch and declaring the port non-blocking, a bigger decision
    than this one.

    AN UNGATED PATH NEVER TAKES A THREAD. The default executor has `min(32, cpus + 4)` workers,
    shared with the streams' snapshots. When every one is held by an ask that waits, the next
    ASK queues — behind other asks, never in front of the loop — and the login page and the
    health check, which present nothing, must not queue with it."""
    if not _gated(path):
        return None
    return await asyncio.to_thread(_gate_verdict, path, credential, query, method, facts)


def _unauthorized(provider) -> dict:
    """The 401's body. A provider with a login page NAMES it (#33), so the page can send the
    browser there instead of prompting for a token that no such deployment issues; `local` has
    none, and its body stays exactly what it was."""
    login = str(getattr(provider, "login_path", "") or "")
    return {"detail": "unauthorized", "login": login} if login else {"detail": "unauthorized"}


#: Where a front end reads the words the server owns (#783): born under `/api/v1/`, with no alias.
VOCABULARY_PATH = "/api/v1/vocabulary"

#: Routes every credential may read, whatever it is scoped to. Deliberately tiny: `whoami` is how
#: a browser discovers which surface to render for itself, and a page that cannot ask that would
#: have to guess — which for a scoped credential means rendering the dashboard it may not read and
#: filling it with 403s. The vocabulary is the words either surface renders with (#783): the same
#: on every deployment of a version, but for the panel's name. The version read says, in `reads`,
#: which typed reads this core serves, `may` among them: a credential that may make a read has to be
#: able to learn that it is served (BeeverForge/beeverforge-panel#332). WHAT ELSE THAT READ SAYS IS
#: STILL THE FLOOR'S, and it is the route that keeps it there (`deployment_version`).
_UNSCOPED_ROUTES = ("/api/whoami", VOCABULARY_PATH, "/api/v1/may", health.VERSION_PATH)

#: Path prefixes that belong to the product area. Everything else under `/api/` is the FLOOR, by
#: default and on purpose: a route added later is out of a scoped credential's reach until
#: somebody decides otherwise, which is the same direction `ActionSpec.scope` defaults in.
_PRODUCT_ROUTES = ("/api/product/", "/api/act/product_")


#: Routes BOTH areas read. A card's preview is exactly what a product-scoped person — the business
#: analyst who asked for the change — wants to click through before it merges (ADR-0050); keeping
#: it on the floor side would hand the link to everybody except the person it is for.
_EVERY_AREA_PREFIXES = ("/api/preview/",)

#: THE PRODUCT OWNER'S READ OF A BOARD (#562): `/api/board/<project>` — one segment, the one read
#: under that prefix — for a project with a product role, the projects the product area reaches.
#: DECIDED HERE, AT THE GATE, and not in the route: the gate holds the credential however it was
#: presented (header, cookie, `?token=`), a route under the prefix added later is the floor's until
#: somebody decides otherwise, and an unknown project and one with no product role are refused
#: alike, so the refusal names nothing. Moving a card is an action, and the action layer refuses a
#: product credential every row outside its area.
#:
#: THE BOARD, AND NOT A PULL REQUEST'S DIFF. The route takes `?card=` — the card view the product
#: owner's own page already reads — and `?pr=`, which answers a pull request's body, diff and review
#: events for any ref the forge knows. Code stays on the floor: a read naming `pr` is refused here,
#: with the same sentence as the rest of the floor.
_PRODUCT_BOARD_READ = re.compile(r"^/api/board/([^/]+)$")

#: The card read and its paged thread are the board read's own detail, so a product credential
#: reaches them for a project with a product role exactly as it reaches the board (the card read is
#: born under `/api/v1/`, so it is matched there and not by its alias).
_PRODUCT_CARD_READ = re.compile(r"^/api/v1/cards/([^/]+)/[^/]+(?:/comments)?$")


def _the_product_owners_board(path: str, scopes, query: str = "") -> bool:
    """Whether `path` with `query` is the board — or one card of it — a product credential may
    read (#562)."""
    if actions.PRODUCT not in scopes:
        return False
    found = _PRODUCT_BOARD_READ.match(_unversioned(path))
    if found is not None and any(key == "pr" and value for key, value in parse_qsl(query)):
        return False
    if found is None:
        found = _PRODUCT_CARD_READ.match(path)
    if not found:
        return False
    try:
        project = ProjectRegistry().get(found.group(1))
    except KeyError:
        return False   # a project nobody registered is refused like the rest
    except Exception:  # noqa: BLE001 — a registry that cannot be read refuses, and says why
        log.warning("the board of %r could not be looked up for a product credential; refused",
                    found.group(1), exc_info=True)
        return False
    return _has_product_role(project)


#: The floor's reads a product admin operating their own product may make (#489). Not the cockpit
#: (`/api/factory/`), which says what the deployment's credentials are.
_PRODUCT_OPERATOR_READS = re.compile(
    r"^/api/(?:floor/([^/]+)|jobs/([^/]+)/[^/]+/detail)$")


def _operated_by(subject, name: str | None = None) -> bool | str | None:
    """Whether `subject` operates the project `name` — or, with none, any — as its product admin.
    None when the registry could not be read, and the sentence saying why when a grant source
    could not: either way nobody can tell."""
    from beeverforge.policy import authz

    try:
        found = ProjectRegistry().list() if name is None else [ProjectRegistry().get(name)]
    except KeyError:
        return False
    except Exception:  # noqa: BLE001 — a registry that cannot be read refuses, and says why
        log.warning("the projects could not be read for a product admin; refused", exc_info=True)
        return None
    if any(authz.operates(subject, project) for project in found):
        return True
    whys = (authz.operator_grants_unread(subject, p, env=os.environ) for p in found)
    return next(filter(None, whys), False)


def _operated_read(path: str, method: str) -> str:
    """The project an operator read names, or `""` for any other request."""
    found = (_PRODUCT_OPERATOR_READS.match(_unversioned(path))
             if method in ("GET", "HEAD") else None)
    return (found.group(1) or found.group(2)) if found else ""


def _a_product_operators_door(path: str, method: str, subject) -> bool | str | None:
    """Whether a credential of the product area passes the AREA check here because its person
    operates their own product (#489). For an act, the area only: which project, and whether this
    row, is the admission's to say (`actions.admit`). Unread is as `_operated_by` says it."""
    from beeverforge.policy import authz

    name = _operated_read(path, method)
    if name:
        return _operated_by(subject, name)
    act = _unversioned(path).removeprefix("/api/act/")
    if method != "POST" or act not in authz.PRODUCT_OPERATOR_ROWS:
        return False
    return _operated_by(subject)


def _scope_of_path(path: str) -> str | None:
    """Which area a request belongs to, or None when every credential may read it. A path under
    `/api/v1/` is in its unversioned alias's area."""
    path = _unversioned(path)
    if path in _UNSCOPED_ROUTES or path.startswith(_EVERY_AREA_PREFIXES):
        return None
    if path.startswith(_PRODUCT_ROUTES):
        return actions.PRODUCT
    return actions.FLOOR


# ── A STREAM ENDS WHEN ITS CREDENTIAL DOES (#208) ───────────────────────────────────────────────
#
# THE GATE RUNS WHEN A REQUEST ARRIVES, AND A STREAM'S REQUEST LASTS AS LONG AS THE TAB. Both
# event streams (and the socket) were authorized exactly once, at the open, and then looped on
# `is_disconnected()` and nothing else. So `/auth/logout` revoked the session in the store and
# the stream it had opened went on delivering every running job, its state and its pull request
# to a browser that was signed out; a credential replaced by a product-only one kept receiving
# the floor it is refused everywhere else; an expired session never expired. The window closed at
# the next reconnect, which on a stable network is when the tab closes.
#
# So whatever stays open re-asks `_gate_verdict` — the SAME function the middleware asks, so it
# holds for whatever answers `identify`: the local rows, a session, OIDC, an add-on's provider —
# with the credential it was OPENED with, on its own clock, and ends when the answer is no.

#: How long a stream runs on its last answer before it asks again. TEN SECONDS, measured rather
#: than felt (2026-09-19, the real sqlite people store, 200 asks each): one ask costs 0.37 ms with
#: one registered person and 1.5 ms with forty (three sessions each, ~200 rows) — it is a fold of
#: up to `READ_LAST` rows, so it grows with the deployment. PER FRAME would be that every 1-2 s
#: for every open tab, for a fact that changes a few times a day. The page's own polls already
#: pay the same ask about three times in ten seconds (every 6, 15, 20 and 60 s, through the
#: middleware), so one more per stream is the same order as what an open tab costs today, and
#: keeps "signed out" from meaning "still streaming for minutes".
#: THE BOUND THIS GIVES: no frame leaves on an answer older than this, and
#: the stream closes at its first frame after that — both streams heartbeat at least every 3 s —
#: so at most `_STREAM_RECHECK_S` + 3 s + one ask after the credential stopped being good. No
#: environment override: neither `_STREAM_TICK` nor `_STREAM_SLOW_S` has one, and a knob that can
#: be set to an hour is this defect, configurable.
_STREAM_RECHECK_S = 10.0

#: What the final event calls each of the gate's refusals — the page's vocabulary, so it does not
#: have to know status codes. Anything else (the 503 of a provider that cannot be built, a check
#: that raised) is `unavailable`: the stream ended and NOBODY was judged.
_ENDED_WHY = {401: "signed_out", 403: "not_allowed", 404: "not_allowed"}
_ENDED_UNAVAILABLE = "unavailable"

#: What the socket's watcher puts on a subscriber's queue in place of a project name. An object,
#: compared by identity: no project can be called this.
_CREDENTIAL_ENDED = object()
_FLOOR_FRAME = object()
_RECHECKED = object()

#: The SSE event's name. A NAMED event on purpose: `onmessage` never sees one, so a page that has
#: not heard of it (a cached copy, a customer's own dashboard) cannot mistake the goodbye for a
#: frame and paint it — which is #181's defect, one transport over.
STREAM_ENDED_EVENT = ENDED


def _stream_clock() -> float:
    """The clock a stream's re-check runs on. A function so a guard can move it, not sleep."""
    return time.monotonic()


class _CredentialWatch:
    """The credential something long-lived was opened with, asked again on the stream's clock."""

    def __init__(self, path: str, credential: str, query: str = "") -> None:
        self.path = path
        self.query = query
        self._credential = credential
        #: What the last ask said about confinement: `None` unconfined, a set when confined.
        self.subject = None
        self.projects: frozenset[str] | None = None
        self._due = _stream_clock() + _STREAM_RECHECK_S

    def follow(self, project: str) -> None:
        self.query = urlencode({"project": project}) if str(project or "").strip() else ""

    def due(self) -> bool:
        return _stream_clock() >= self._due

    def seconds_left(self) -> float:
        return max(0.0, self._due - _stream_clock())

    async def asked(self) -> dict | None:
        """None while the credential opens this path; else the gate's answer, typed: `why`,
        `status`, and the gate's own body. THE SOCKET'S HANDSHAKE IS THIS, ASKED FIRST — so what
        a socket is opened on and what it is ended on ten seconds later cannot be two rules.

        A CHECK THAT COULD NOT BE MADE IS NOT A VERDICT, AND THE STREAM STILL ENDS. The gate does
        the same to a request: a provider that cannot be built is a 503, and one that raises — the
        contract says it never does, an add-on may — is a 500; neither is served. Failing OPEN
        here would make an already-open stream the one surface still delivering the floor while
        the deployment can vouch for nobody, including for this stream's own reconnect. So it
        ends, says `unavailable` rather than accusing anybody of having signed out, and the page
        reopens it once a read is answered again. To reverse: `return None` from the `except`.

        OFF THE EVENT LOOP, as every ask is: see `_ask_the_gate`."""
        facts: dict = {}
        try:
            refused = await _ask_the_gate(self.path, self._credential, self.query, "GET", facts)
        except Exception as exc:  # noqa: BLE001 — said by name below; a stream must not die mute
            # THE CREDENTIAL NEVER REACHES A LOG. An add-on's exception text is not ours, and
            # "invalid token <the token>" is a sentence somebody would write.
            said = str(exc)[:160]
            if self._credential:
                said = said.replace(self._credential, "<credential>")
            log.error("BEEVERFORGE_STREAM_UNCHECKED the credential behind %s could not be asked "
                      "about (%s: %s) — nothing is streamed on an answer nobody can give",
                      self.path, type(exc).__name__, said)
            refused = _Refusal(503, {"detail": "the credential this stream was opened with "
                                               "could not be checked again"})
        self._due = _stream_clock() + _STREAM_RECHECK_S
        if refused is None:
            if "subject" in facts:
                self.subject = facts["subject"]
            if "projects" in facts:
                self.projects = facts["projects"]
            return None
        why = _ENDED_WHY.get(refused.status, _ENDED_UNAVAILABLE)
        return {"why": why, "status": refused.status, **refused.body}

    async def ended(self) -> dict | None:
        """`asked`, of something ALREADY OPEN: what the final event says, and the log line that
        says a stream was cut. A refused open is not a stream that ended, and is not logged as
        one — the gate already logs the refusals it always did (`DENIED_SCOPE_READ`)."""
        said = await self.asked()
        if said is not None:
            log.info("BEEVERFORGE_STREAM_ENDED %s ended: %s (%s)", self.path, said["why"],
                     said["status"])
        return said


def _close_code(why: str) -> int:
    """The WebSocket close code for one of the gate's answers: 1008 (policy violation) for a
    refusal, 1011 (the server could not) when nobody was judged. One mapping, for a socket
    refused at the open and one ended later."""
    return 1011 if why == _ENDED_UNAVAILABLE else 1008


async def _while_the_credential_holds(request: Request, frames, watch=None, *, cut=False):
    """`frames`, for as long as the credential `request` arrived with still opens its path.

    ASKED BEFORE A FRAME LEAVES, not after: the property is that nothing is delivered on an answer
    older than `_STREAM_RECHECK_S`, and asking after the `yield` would hand over one more frame
    of the floor first. `cut` is for frames made for the projects `watch` held when they were read
    and made again each time: one read before those projects changed is not delivered. A stream
    that tells each thing once keeps it. When the answer is no the stream says so ONCE, in a
    typed event, and ends — EventSource cannot see a status code, so a bare close would read as a network drop
    and be reconnected into a refusal it also cannot see."""
    if watch is None:
        watch = _CredentialWatch(request.url.path, _credential_of(request), request.url.query)
        state = getattr(request, "state", None)
        watch.projects = getattr(state, "confined_to", None)
        watch.subject = getattr(state, "subject", None)
    async with contextlib.aclosing(frames):
        pending = None
        while True:
            if watch.due():
                before = watch.projects
                ended = await watch.ended()
                if ended is not None:
                    yield f"event: {STREAM_ENDED_EVENT}\ndata: {json.dumps(ended, sort_keys=True)}\n\n"
                    return
                if cut and watch.projects != before:
                    pending = None
            if pending is None:
                try:
                    pending = await frames.__anext__()
                except StopAsyncIteration:
                    return
                continue
            yield pending
            pending = None


def _event_stream(request: Request, frames, watch=None, *, cut=False) -> StreamingResponse:
    """THE ONLY WAY THIS PANEL ANSWERS `text/event-stream`. One seam, so a third stream cannot
    forget to ask: `tests/test_a_stream_ends_when_its_credential_does.py` enumerates `app.routes`
    and fails the suite for any route that builds a streaming response some other way."""
    return StreamingResponse(_while_the_credential_holds(request, frames, watch, cut=cut),
                             media_type="text/event-stream")


def require_auth(authorization: str = Header(default="")) -> None:
    """Gate every mutating endpoint on a credential the deployment configured.

    OPEN ONLY WHEN NOTHING IS CONFIGURED — the documented local-development posture, and the one
    question `LocalIdentity.open_to_everyone` exists to answer separately from `identify`. The two
    point opposite ways: with nothing set every request is unauthenticated AND permitted, while
    with something set an unresolvable credential must be refused. An earlier version of this
    function asked only whether `BEEVERFORGE_PANEL_TOKEN` was set, so a deployment that migrated to
    per-person tokens (C-26) and removed the shared one would have had a WIDE OPEN panel — the
    exact direction this gate must never fail in.

    Honours both: a per-person token from `BEEVERFORGE_PANEL_TOKENS`, and the legacy shared one."""
    door = _admission(authorization.removeprefix("Bearer ").strip())
    if door.unavailable:
        # A provider that cannot be built, or one that could not read the people it answers
        # from: the safe reading of "I cannot check credentials" is not "let everyone in".
        raise HTTPException(status_code=503, detail=door.unavailable)
    if not door.open and door.subject is None:
        raise HTTPException(status_code=401, detail="unauthorized")


_AUTH = [Depends(require_auth)]


def _reads(model: type[BaseModel]) -> dict:
    """What a read route declares about its body (#678): the model it answers in, and that a key it
    left out stays out — `read_models` says why the bodies are unchanged by it."""
    return {"response_model": model, "response_model_exclude_unset": True}


#: Where the reads that declare their model are served (#678): a front end of one's own builds on
#: those shapes, so the address it reads says which version of them it is.
API_V1 = "/api/v1"


def _read(path: str, model: type[BaseModel], *, refusals: dict[int, str] | None = None,
          alias: bool = True):
    """Serve a typed read at `/api/v1/…` and at `path`, its unversioned alias, marked deprecated in
    the API's description. ONE HANDLER, ONE MODEL, both addresses: a client still
    on the alias is answered the body the versioned read answers. The alias period and what ends it
    are in `docs/reference/the-front-end-api.md`.

    A READ ADDED SINCE THE ALIASES HAS NONE: `alias=False` serves it at `/api/v1/…` alone, in the
    area its unversioned address would be in.

    `refusals` are the statuses the read itself refuses with, each with when — described on both
    addresses in the core's one refusal shape (`read_models.Refusal`), so a client of the
    description reads them beside the body."""
    described = {status: {"model": read_models.Refusal, "description": when}
                 for status, when in (refusals or {}).items()}
    extra = {"responses": described} if described else {}

    def register(handler):
        app.get(API_V1 + path.removeprefix("/api"), **_reads(model), **extra)(handler)
        if alias:
            app.get(path, deprecated=True, **_reads(model), **extra)(handler)
        _VERSIONED_READS.append(compile_path(API_V1 + path.removeprefix("/api"))[0])
        return handler
    return register


#: The 404 of a read that answers `_project_or_404`, as the description says it: a client branching
#: on the statuses the description names had none to branch on.
_NO_SUCH_PROJECT = "no project of that name in this deployment"

#: The addresses `_read` served under `/api/v1`, as the router matches them.
_VERSIONED_READS: list[re.Pattern] = []

# The handler is defined before the read-registration helper because the preview gateway is
# near its sibling routes. Register it here so both addresses use the same model and gate.
_read("/api/preview/{project}/{unit}", read_models.PreviewRead)(preview_link)


def _unversioned(path: str) -> str:
    """`path` as its alias: the gate decides an area once, by the unversioned address. ONLY FOR A
    TYPED READ REGISTERED UNDER `/api/v1`: any other path under it keeps its own address, so it
    cannot inherit an area by sharing a prefix with a read — it is the floor's, and not found."""
    if any(read.match(path) for read in _VERSIONED_READS):
        return "/api" + path.removeprefix(API_V1)
    return path


# ── the panel as a transport over the action layer (C-23) ────────────────────────────────────────

#: `Outcome.code` → HTTP status. A test asserts every code in `actions.CODES` has a row here: a
#: code with no mapping falls through to 200 and reports a refusal as a success, which is the
#: silent-failure shape this platform exists to make impossible.
_STATUS = {
    actions.OK: 200,
    actions.INVALID: 400,
    actions.DENIED: 403,
    actions.NOT_FOUND: 404,
    actions.CONFLICT: 409,
    actions.UNAVAILABLE: 503,
    actions.FAILED: 500,
    actions.UNIMPLEMENTED: 501,
}

#: Every status an action's own refusal is sent with, read from the code-to-status mapping.
_ACTION_REFUSAL_STATUSES = frozenset(_STATUS[code] for code in actions.CODES if code != actions.OK)


class HTTPRefusal(BaseModel):
    """A refusal raised as an HTTPException: the route's or the action's own sentence."""

    detail: str


def _detail_refusals(*also: int) -> dict:
    """The `{detail}` refusal described at every status an action's refusal maps to, and `also`."""
    return {status: {"model": HTTPRefusal, "description": "The request was refused."}
            for status in sorted(_ACTION_REFUSAL_STATUSES | set(also))}


def _subject(request: Request):
    """WHO is asking, resolved by the deployment's identity provider (C-26).

    The panel's credential used to be a shared password, so "who approved that production release"
    had no answer: everybody holding the token was the same person. `BEEVERFORGE_PANEL_TOKENS` now names
    one secret per person, and the provider turns the bearer token into a `Subject`.

    THE LEGACY SHARED TOKEN STILL RESOLVES — to `UNKNOWN`, deliberately. Breaking every existing
    deployment's panel to close an audit gap would close it by locking everyone out; instead the
    gap appears in the audit line as the word `anonymous`, which is a thing you can grep for.

    AN ANONYMOUS SUBJECT IS THE CREDENTIAL'S OWN, WHATEVER THE REQUEST SAYS ABOUT ITSELF. It has
    no id, and it keeps the groups the credential asserts — the shared board and product tokens
    are anonymous AND scoped (`identity/local.py`). This used to answer `UNKNOWN` when no
    `X-BeeverForge-Actor` was sent, and `UNKNOWN` asserts no group: measured on 2026-10-19, the
    shared board token without that header reached `preview_start`, a row of the product area,
    and the shared product token was vouched for as an operator on the product rows that ask
    `may_enter(FLOOR)`. With the header, the same tokens were scoped. Leaving a header out must
    never widen a credential, so the header no longer reaches the subject at all: it is a label,
    read by `_actor` only, and only as `Actor.label` (`_label_of`).

    AND THE CREDENTIAL IS THE ONE THE GATE ADMITTED (`_credential_of`): the Bearer header, else
    the credential cookie, else `?token=`. This read the Bearer header alone, so a request the
    gate let in by its cookie or its query resolved no credential at all — `UNKNOWN` again, the
    same widening by another transport: measured on 2026-10-19, `GET /api/whoami` with the shared
    board token answered `scopes: ["floor"]` by header and `null` by cookie and by `?token=`. A
    route behind `require_auth` presents the header, which `_credential_of` reads first, so for
    those nothing changes."""
    subject = _subject_of(_credential_of(request))
    if subject.known:
        return subject
    from beeverforge.identity.base import UNKNOWN

    return type(subject)(id="", display=subject.display or UNKNOWN.display,
                         via=subject.via or UNKNOWN.via,
                         groups=tuple(getattr(subject, "groups", ()) or ()),
                         roles=tuple(getattr(subject, "roles", ()) or ()))


#: How long a label may be: it is written into the audit line, and a header is not a document.
_LABEL_MAX = 80


def _correlation_of(connection) -> str:
    """The correlation id a request may pass in `X-Correlation-Id`, or `""`.

    A HEADER IS UNTRUSTED INPUT: only the documented shape (at most `CORRELATION_MAX` safe
    characters) is taken; anything else is ignored and `perform` generates a fresh id. It is a
    label for the audit record and the job's events, never an authority or a credential."""
    from beeverforge.observability.audit import CORRELATION_HEADER, sanitize_correlation_id

    try:
        return sanitize_correlation_id(connection.headers.get(CORRELATION_HEADER) or "")
    except (AttributeError, TypeError):  # a connection without headers names no correlation id
        return ""


def _label_of(request) -> str:
    """What an anonymous caller SAYS it is — `X-BeeverForge-Actor` — and nothing more.

    A DISPLAY HINT, NEVER AN IDENTITY. A script or a bot on a shared token may say what it is, and
    the action layer's audit line prints it beside the credential it actually used. It is never an
    id, a `by`, a voucher or the person a gate is asked about: until 2026-10-19 the label became
    the subject's display, the answer route recorded `id or display` as who answered and handed it
    to the product gate as the person deciding, and `run_staged` recorded it as who pressed — so a
    shared token sending a product admin's id was asked about AS that admin. Read here and nowhere
    else (`tests/test_a_shared_credential_is_who_it_is.py` holds that)."""
    return (request.headers.get("x-beeverforge-actor") or "").strip()[:_LABEL_MAX]


def _subject_of(credential: str):
    """WHO one credential names, or `UNKNOWN` — the provider's answer, asked the one way.

    `_subject` asks it for whatever `_credential_of` read from a request; the product socket asks
    it for whatever `_credential_of` read at its handshake (a browser cannot set a header on a
    socket, so that is the cookie), because the person a request or a socket speaks as must be the
    person the gate admitted."""
    from beeverforge.identity import build_identity
    from beeverforge.identity.base import UNKNOWN

    try:
        return build_identity().identify(credential=credential, via="panel") or UNKNOWN
    except Exception:  # noqa: BLE001 — a door that throws is a door nobody can walk through
        log.warning("the identity provider could not answer; treating the caller as anonymous",
                    exc_info=True)
        return UNKNOWN


def _actor(request: Request) -> actions.Actor:
    """Who the panel says is asking, as the action layer's subject.

    `admin` IS STILL TRUE FOR ANY CALLER THAT GOT THIS FAR, and that is the panel's own posture
    rather than an oversight: holding a panel credential is what admin means on this surface, and
    `require_auth` already refused everyone else. What changed in C-26 is that the audit line now
    carries WHO, instead of the word "panel" for every person who ever held one token.

    Per-project authorization — `policy.authz` over `project.admins` — is deliberately NOT applied
    here. The panel is the operator's console for the whole deployment; making it obey a per-project
    allowlist is a real decision with a real migration behind it (every existing deployment would
    have to list its own operators before the panel worked again), and it belongs to whoever turns
    that on, not to the commit that made identity possible.

    SCOPE IS A DIFFERENT QUESTION FROM ADMIN, and this is where the deployment's answer arrives
    (#98). A credential issued from `BEEVERFORGE_PRODUCT_TOKENS` asserts the `product` group, and that
    becomes `Actor.scopes` — so the holder is an admin OF THE PRODUCT AREA (they must be; accepting
    a requirement is the most consequential act there) and is refused `merge`, `skip` and every
    other floor row by name. A credential asserting no groups is unscoped, which is every actor
    that existed before this and is why the mapping is `None` rather than an empty set.

    A CALLER NOBODY NAMED MAY LABEL ITSELF, and the label is carried as `Actor.label` — beside the
    actor, never in its id or its display (`_label_of`). A person the provider named carries none:
    they must not be able to rename themselves in the audit trail."""
    actor = _actor_of(request, _subject(request), label=_label_of(request),
                      credential=_credential_of(request))
    # A PRODUCT ADMIN READING THEIR OWN PRODUCT'S FLOOR IS CONFINED TO IT (#489): what the read
    # answers holds no other project's work
    if actor.scopes is not None and actions.FLOOR not in actor.scopes:
        name = _operated_read(request.url.path, request.method)
        if name and actor.may_touch(name):
            return replace(actor, projects=frozenset({name}))
    return actor


def _actor_of(connection, subject, *, label: str = "", credential: str = "") -> actions.Actor:
    """`_actor`, for a subject already resolved — a request's, or a socket's (`HTTPConnection`
    either way, so the conversation is keyed off the same cookies).

    AN ANONYMOUS SUBJECT STAYS ANONYMOUS (#759): its id is empty, and "panel" is only what it is
    CALLED. An id of "panel" let the shared token vouch for an invitation as if it were somebody.
    Asked by `known`, the one spelling of "anonymous" (`identity/base.py`), so a subject a provider
    marked anonymous carries no id here even if it filled one in.

    `label` is what the request said about itself (`_label_of`): kept for an anonymous subject, as
    a hint beside it, and dropped for a named one.

    A NAMED SUBJECT RIDES ALONG WITH ITS CREDENTIAL, because a production approval is by
    the person who is signed in and a provider's step-up reads that credential; an anonymous one
    carries neither."""
    from beeverforge.policy import authz
    from beeverforge.policy.vocabulary import ADMIN

    subject = _with_the_open_deployments_role(subject)
    known = getattr(subject, "known", False)
    roles = authz.roles_of(subject, env=os.environ)
    scopes = _scopes_of(subject)
    projects = _projects_of(subject)
    admin = any(authz.satisfies(role, ADMIN) for role in roles)
    return actions.Actor(id=(subject.id or "") if known else "",
                         display=subject.display or subject.id or "panel",
                         via="panel", admin=admin, scopes=scopes, roles=frozenset(roles),
                         projects=projects,
                         conversation=_conversation_of(connection, subject),
                         label="" if known else label,
                         subject=subject,
                         credential=str(credential or "") if known else "",
                         identity_provider=str(getattr(subject, "via", "") or ""),
                         correlation_id=_correlation_of(connection))


def _with_the_open_deployments_role(subject):
    """A caller nobody identified and whose credential grants no role: the deployment configured no
    credential, so whoever got in holds what the shared panel token holds, `admin`, and no more.
    Never `approver` or `product-owner` (ADR-0057 D3)."""
    from beeverforge.policy import authz
    from beeverforge.policy.vocabulary import ADMIN

    if getattr(subject, "known", False) or authz.roles_of(subject, env=os.environ):
        return subject
    return type(subject)(id="", display=subject.display or subject.id or "panel", via=subject.via,
                         groups=tuple(getattr(subject, "groups", ()) or ()), roles=(ADMIN,))


#: The cookie a browser nobody has identified carries, so that ITS conversation with the product
#: role is its own (#33). Minted by the front end in the browser, read here; a client that sends
#: none shares the project-wide conversation, which is what every client did before.
VISITOR_COOKIE = "beeverforge_visitor"
_VISITOR_SHAPE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def _conversation_of(request: Request, subject) -> str:
    """Which conversation with the product role this request belongs to.

    A KNOWN PERSON IS THEIR OWN KEY, from either identity row — a token, an invitation, an SSO
    login — so what Ana said yesterday from her phone is the thread Ana continues today from her
    laptop, and never Bruno's. Reads stay ungated (*"what the product promises is not a secret
    from the channel it is discussed in"*): an unidentified browser gets a conversation keyed by
    the visitor cookie the page set, isolated and directed even before anybody is known — and
    filing, confirming and accepting still require a known subject, which the rows check."""
    # MINTED WITH THE PREFIXES THE ROWS REFUSE TO TAKE FROM A CALLER (`product/conversation.py`):
    # one definition, so a surface that spelled its key differently would be a room by accident.
    from beeverforge.product.conversation import PERSON, VISITOR
    if getattr(subject, "known", False):
        return f"{PERSON}{subject.id}"
    # A request without a cookie jar (a script's, a test's) is a request with no cookie — the
    # answer is the project-wide conversation, never an exception at the door.
    cookies = getattr(request, "cookies", None) or {}
    visitor = str(cookies.get(VISITOR_COOKIE, "") or "").strip()
    return f"{VISITOR}{visitor}" if _VISITOR_SHAPE.match(visitor) else ""


def _scopes_of(subject) -> frozenset[str] | None:
    """The action-layer scopes a subject's asserted groups grant, or None for an unscoped one.

    ONLY GROUPS THAT NAME A REAL SCOPE COUNT. A buyer's identity provider asserts dozens of groups
    that mean nothing here, and treating an unrecognised one as a scope would either deny somebody
    for holding an unrelated group or, worse, invent an area. So this INTERSECTS with the registry:
    a subject carrying only foreign groups is unscoped, exactly as it was before scopes existed."""
    from beeverforge.policy import authz
    from beeverforge.policy.vocabulary import areas_of

    roles = authz.roles_of(subject, env=os.environ)
    if roles:
        areas = areas_of(roles)
        return None if set(actions.SCOPES) <= set(areas) else (frozenset(areas) or None)
    known = frozenset(getattr(subject, "groups", ()) or ()) & actions.SCOPES
    return known or None


def _projects_of(subject) -> frozenset[str] | None:
    """The projects a subject's `project:<name>` groups confine it to, or None when unconfined.

    Several groups confine to their union; no project group leaves the credential as it was. None
    and an empty set differ as scopes do: None is nobody restricted it, the empty set is somebody
    confined it to nothing (a `project:` group with no name)."""
    return confinement_of(getattr(subject, "groups", ()) or ())


def _request_actor(request: Request | None) -> actions.Actor | None:
    """`_actor` for a route that is also called directly (no request): None means unconfined."""
    return _actor(request) if request is not None else None


def _visible(actor: actions.Actor | None, project: object) -> bool:
    """Whether `project` is in `actor`'s confinement - True for an unconfined caller, and False for
    an item that names no project when the caller is confined."""
    if actor is None or actor.projects is None:
        return True
    name = str(project or "").strip()
    return bool(name) and actor.may_touch(name)


def _engines_cut(actor: actions.Actor | None) -> dict:
    """What `view.list_jobs` is told of a confined reader, so its limit counts their jobs only;
    nothing for an unconfined one."""
    if actor is None or actor.projects is None:
        return {}
    return {"projects": frozenset(actor.projects)}


def _kept(rows, actor: actions.Actor | None) -> list:
    return [row for row in rows if _visible(actor, row.get("project"))]


def _kept_none(rows, actor: actions.Actor | None):
    return None if rows is None else _kept(rows, actor)


def _list_answer(actor: actions.Actor | None, items: list):
    """A list for an unconfined caller, and `{items, confined_to}` for a confined one."""
    if actor is not None and actor.projects is not None:
        return {"items": items, "confined_to": sorted(actor.projects)}
    return items


def _confined_field(actor: actions.Actor | None) -> dict:
    return ({"confined_to": sorted(actor.projects)}
            if actor is not None and actor.projects is not None else {})


def _visible_projects(projects, project: object) -> bool:
    if projects is None:
        return True
    name = str(project or "").strip()
    return bool(name) and name in projects


def _watcher_is_confined(schedule_id: str, projects) -> bool:
    from beeverforge.runtime.temporal.vocabulary import (
        PRODUCT_SCHEDULE_PREFIX,
        WATCH_SCHEDULE_PREFIX,
    )

    for prefix in (WATCH_SCHEDULE_PREFIX, PRODUCT_SCHEDULE_PREFIX):
        lead = f"{prefix}-"
        if schedule_id.startswith(lead):
            return schedule_id[len(lead):] in projects
    return False


def _confined_intake(intake, projects):
    """The poller's switch for a confined caller: the rounds of their own projects only, and no
    pause note, which is free text that may name any project."""
    if not isinstance(intake, dict) or projects is None:
        return intake
    watchers = intake.get("watchers")
    if isinstance(watchers, dict):
        intake = {**intake,
                  "watchers": {sid: row for sid, row in watchers.items()
                               if _watcher_is_confined(sid, projects)}}
    return {**intake, "note": ""} if "note" in intake else intake


def _confined_floor(inputs, projects):
    from dataclasses import replace

    def kept(rows):
        return None if rows is None else [row for row in rows
                                          if _visible_projects(projects, row.get("project"))]

    rows = inputs.projects
    if rows is not None:
        rows = [row for row in rows
                if str(row.get("name") or "") in projects]
    return replace(inputs, jobs=kept(inputs.jobs), inbox=kept(inputs.inbox),
                   projects=rows, intake=_confined_intake(inputs.intake, projects),
                   watches=kept(inputs.watches), breakdowns=kept(inputs.breakdowns),
                   turns=kept(inputs.turns))


async def _with_the_confined_budget(inputs, projects):
    """The floor's budget, judged over the credentials that serve a confined project. A summary
    that is neither low nor unread says nothing about any project, so it is kept."""
    from dataclasses import replace

    if (inputs.budget or {}).get("state") not in ("low", "unread"):
        return replace(inputs, budget={k: v for k, v in inputs.budget.items() if k != "error"}
                       ) if inputs.budget else inputs
    from beeverforge.floor.reading import budget_summary, budgets

    try:
        rows = await asyncio.to_thread(budgets)
    except Exception as exc:  # noqa: BLE001 — unread is what the floor says of it
        log.warning("could not read the budget for a confined floor (%s)", type(exc).__name__)
        return replace(inputs, budget={"state": "unread"})
    theirs = [{k: v for k, v in row.items() if k != "error"}
              for row in rows if set(row.get("projects") or []) & projects]
    return replace(inputs, budget=budget_summary(theirs))


def _confined_snapshot(snapshot, projects, project: str) -> dict:
    if projects is None:
        return snapshot
    shown = snapshot.get("projects")
    if shown is not None:
        shown = [row for row in shown if _visible_projects(projects, row.get("name"))]
    return {"projects": shown,
            **({"chat": snapshot.get("chat")}
               if project and project in projects else {})}


def _confined_temporal(frame: dict, projects) -> dict:
    if projects is None:
        return frame
    answer = dict(frame)
    jobs = answer.get("jobs")
    if jobs is not None:
        answer["jobs"] = [job for job in jobs
                          if _visible_projects(projects, job.get("project"))]
    if isinstance(answer.get("intake"), dict):
        answer["intake"] = _confined_intake(answer["intake"], projects)
    answer["confined_to"] = sorted(projects)
    return answer


def _raise_unless_ok(outcome: actions.Outcome) -> None:
    """Turn a refusal into the HTTP error the panel already knows how to render.

    `detail` carries the action's own sentence rather than a status phrase, because that sentence
    is the entire reason the layer returns prose alongside a code — a 409 reading "Conflict" sends
    an operator to the logs, and one reading "#250 is not parked waiting for anybody" does not."""
    if not outcome.ok:
        raise HTTPException(status_code=_STATUS.get(outcome.code, 500), detail=outcome.message)


def _refused_approval(outcome: actions.Outcome) -> JSONResponse | None:
    """A refused approval's 403 carries what `/api/act/{name}` carries, so a front end reads
    `data.reason` and not the sentence. Every other refusal is raised as `_raise_unless_ok` does,
    so a project nobody registered and one outside a confinement keep answering alike."""
    if outcome.code == actions.DENIED:
        return _catalog_refusal(outcome)
    _raise_unless_ok(outcome)
    return None


def _catalog_refusal(outcome: actions.Outcome) -> JSONResponse:
    """One action's refusal as `/api/act/{name}` renders it (#1173): the whole outcome, its status
    mapped from its code, and its sentence in `detail`."""
    return JSONResponse({"ok": False, "message": outcome.message, "code": outcome.code,
                         "data": dict(outcome.data), "detail": outcome.message},
                        status_code=_STATUS.get(outcome.code, 500))


def _answered_outcome(outcome: actions.Outcome, *, reason: str = "") -> actions.Outcome:
    """An outcome for a route audit line when the route itself refused (#1173): the code maps to
    the HTTP status and `reason` is the word a program branches on."""
    return actions.refused(outcome.code, outcome.message, reason=reason or outcome.code)


def _read_events(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out: list[dict] = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                log.debug("skipping an unreadable journal line")
    return out


def _box_health(project) -> dict:
    """The box's verdict — now `box_prove.health`, kept here as the web layer's name for
    it (#144). Moved because the floor ladder and the CLI need the same answer, and a
    second copy is how two surfaces come to disagree about whether a card gets taken."""
    from beeverforge.box_prove import health

    return health(project)


#: How long the stream keeps a project's box health (#86). A minute: the verdict changes when a proof
#: is taken, a manifest moves or a project is registered or changed, and the first and last of those
#: forget the entry in this process (`_forget_box`); what happens in another process (a worker's
#: proof, an edit by `beeverforge` on the host) is seen within the window. Every two seconds cost
#: each project a git sync through the repository cache and an image or harness check — 152 git calls
#: and 7 to 21 seconds on 19 projects — so a tick never finished and each open panel kept a thread
#: running git. Only the stream reads through it: `/api/projects` and the floor answer directly.
_BOX_MEMO_WINDOW_S = 60.0

#: Where the window is read from; a test replaces it with a fake clock.
_box_clock = time.monotonic

#: project name → (when it stops being served, the box health read then).
_box_memo: dict[str, tuple[float, dict]] = {}
_box_memo_lock = threading.Lock()

#: Bumped by every forget, so a read that was in flight while a proof was taken or a project was
#: edited does not store the verdict it began with: that would outlive the very event that forgot it.
_box_forgets = 0

#: Set around the stream's read of the projects, so `list_projects` — the handler the panel's
#: `/api/projects` serves as well — reads through the memo only when the stream asks.
_box_remembered: ContextVar[bool] = ContextVar("box_remembered", default=False)


#: How long the list of projects waits for one box. A read is a git fetch and docker calls, each
#: with a limit of minutes, behind a sync lock waited for longer still; a healthy one is about a
#: second. Past this the box is told as `unknown` and the read is left to finish by itself.
_BOX_READ_LIMIT_S = 10.0


@dataclass(eq=False)
class _BoxRead:
    """The one read of a project's box that is out, shared by everybody who asks while it is."""

    deadline: float             # on `time.monotonic`, counted from when the read began
    forgets: int                # `_box_forgets` when it began
    answer: Future = field(default_factory=Future)
    given_up: bool = False      # the log was told


#: project name → the read of its box that has not returned yet.
_box_reads: dict[str, _BoxRead] = {}

#: The reads one list began for itself, all before it waits for any: boxes that do not answer then
#: cost the list one limit together, not one each.
_box_begun: ContextVar[dict[str, _BoxRead] | None] = ContextVar("box_begun", default=None)


def _start_box_read(project) -> _BoxRead:
    """The read of this box that is out, else a new one, on a thread of its own: a read that never
    returns holds that one thread and none of the request's.

    A read begun before a forget is waited for and then taken anew; past its limit it is handed
    back as it is, so a box that hangs never has a second read."""
    while True:
        with _box_memo_lock:
            read = _box_reads.get(project.name)
            if read is None:
                read = _BoxRead(deadline=time.monotonic() + _BOX_READ_LIMIT_S,
                                forgets=_box_forgets)
                _box_reads[project.name] = read
                break
            if read.forgets == _box_forgets or time.monotonic() >= read.deadline:
                return read
        wait_for_futures([read.answer], timeout=max(0.0, read.deadline - time.monotonic()))
    try:
        threading.Thread(target=copy_context().run, args=(_run_box_read, project, read),
                         name=f"box-read-{project.name}", daemon=True).start()
    except RuntimeError as exc:  # no thread to be had: the next asker tries again
        with _box_memo_lock:
            _box_reads.pop(project.name, None)
        read.answer.set_exception(exc)
    return read


def _run_box_read(project, read: _BoxRead) -> None:
    value, failure = None, None
    try:
        value = _box_health(project)
    except BaseException as exc:  # noqa: BLE001 — handed to whoever waits
        failure = exc
    with _box_memo_lock:
        _box_reads.pop(project.name, None)
    if failure is None:
        read.answer.set_result(value)
    else:
        read.answer.set_exception(failure)


def _box_unread() -> dict:
    """What is said of a box that could not be read: a statement about our reading."""
    return {"state": "unknown", "detail": "the box could not be read from here",
            "gate": "", "image": "", "at": ""}


def _bounded_box_health(project) -> dict:
    """`_box_health`, waited for no longer than `_BOX_READ_LIMIT_S` from when the read began."""
    read = (_box_begun.get() or {}).get(project.name)
    if read is None or read.forgets != _box_forgets:
        read = _start_box_read(project)
    wait_for_futures([read.answer], timeout=max(0.0, read.deadline - time.monotonic()))
    if read.answer.done():
        return copy.deepcopy(read.answer.result())
    with _box_memo_lock:
        first, read.given_up = not read.given_up, True
    if first:
        log.warning("gave up on reading the box of %s after %ss; it is told as unknown",
                    project.name, _BOX_READ_LIMIT_S)
    return _box_unread()


def _box_is_remembered(name: str) -> bool:
    with _box_memo_lock:
        held = _box_memo.get(name)
    return held is not None and _box_clock() < held[0]


def _forget_box(project: str) -> None:
    """The next tick reads this project's box again."""
    global _box_forgets
    with _box_memo_lock:
        _box_forgets += 1
        _box_memo.pop(project, None)


def _forget_after(action: str, params: dict | None, name: str = "") -> None:
    """Forget a project's entry after an action that can change its box, whatever came of it: a
    refused or failed row may still have moved the registry or a proof, and a read is cheaper than
    a stale verdict."""
    if action in _BOX_ACTIONS or action.startswith("project_"):
        project = name or str((params or {}).get("project") or "")
        if project:
            _forget_box(project)


#: The rows beside `project_*` that prove a box, register a project or toggle it.
_BOX_ACTIONS = frozenset({"box_prove", "enable", "product_start", "product_first_source"})


def _stream_box_health(project) -> dict:
    """`_box_health`, remembered for `_BOX_MEMO_WINDOW_S`. A read that raises is not remembered:
    it is `unknown`, which is a statement about our reading, and the next tick tries again."""
    now = _box_clock()
    with _box_memo_lock:
        held = _box_memo.get(project.name)
        forgets = _box_forgets
    if held is not None and now < held[0]:
        return copy.deepcopy(held[1])   # every reader its own: a caller's edit never reaches the memo
    try:
        read = _bounded_box_health(project)
    except Exception as exc:  # one project's box must not empty the stream
        log.warning("stream: could not read the box of %s (%s)", project.name, str(exc)[:160])
        return _box_unread()
    # AN UNKNOWN IS NOT REMEMBERED, returned or raised (the review of #800): it is a statement
    # about our reading — a git or cache failure inside `health` — and the next tick asks again,
    # as `floor.reading.intake_cached` does not keep an unknown either.
    if (read or {}).get("state") == "unknown":
        return read
    with _box_memo_lock:
        if forgets == _box_forgets:
            _box_memo[project.name] = (now + _BOX_MEMO_WINDOW_S, copy.deepcopy(read))
    return read


def _forget_removed_boxes(present: set[str]) -> None:
    with _box_memo_lock:
        for name in [n for n in _box_memo if n not in present]:
            del _box_memo[name]


@_read("/api/floor", read_models.FloorRead)
@_read("/api/floor/{project}", read_models.FloorRead)
async def floor_state(project: str = "", request: Request = None) -> dict:
    """Is the factory working? — the platform's answer, for anybody who asks (#144).

    A THIN MAPPING ONTO A NEUTRAL MODULE, deliberately. The nine-rung ladder that produces this
    lived in the default front end's JavaScript, so it was a capability of one screen: a Slack bot asked the
    same question would have had to re-implement it, and the two would have drifted exactly as the
    five computations inside the panel already had (#141). This route derives nothing — every word
    it returns was decided by `beeverforge.floor`.

    WHAT THIS ENDPOINT CANNOT ANSWER, and no server can: whether the CLIENT has gone blind. "This
    page has heard nothing for three minutes" is a fact about a socket in somebody's tab. A caller
    wraps that around this; see `beeverforge/floor/__init__.py`.

    Scoped like every other floor read (`_scope_of_path` → `actions.FLOOR`), so a product-scoped
    credential is refused here exactly as it is on `/api/projects`.
    """
    from beeverforge import floor

    actor = _request_actor(request)
    inputs = await floor.gather(want=floor.EVERYTHING, **_engines_cut(actor))
    if actor is not None and actor.projects is not None:
        inputs = _confined_floor(inputs, actor.projects)
        inputs = await _with_the_confined_budget(inputs, actor.projects)
    answer = floor.state(inputs, project).as_dict()
    answer.update(_confined_field(actor))
    return answer


@_read("/api/projects", read_models.ProjectsRead)
def list_projects(request: Request = None) -> object:
    actor = _request_actor(request)
    box_of = _stream_box_health if _box_remembered.get() else _bounded_box_health
    registered = ProjectRegistry().list()
    if _box_remembered.get():
        _forget_removed_boxes({p.name for p in registered})
    projects = [p for p in registered if _visible(actor, p.name)]
    begun = _box_begun.set({p.name: _start_box_read(p) for p in projects
                            if not (_box_remembered.get() and _box_is_remembered(p.name))})
    try:
        rows = [
            {
                "name": p.name, "repo_path": p.repo_path,
                "tracker": p.tracker.kind,
                "forge": p.forge.kind if p.forge else p.tracker.kind,
                "ci": p.ci.kind if p.ci else p.tracker.kind,
                "board": p.tracker.options.get("board_number"),
                "enabled": p.enabled,
                "rounds": getattr(p, "rounds", "on"),
                # WHY IT TRAVELS WITH THE PROJECT ROW rather than on its own endpoint: `enabled` is
                # already here and the two are read together — "the poller includes this project" and
                # "the poller will refuse every card anyway" is one answer, and splitting it across two
                # requests is how a panel comes to show a green project with a dead queue.
                "box": box_of(p),
                # WHY A CARD JUMPED THE QUEUE: the labels this project picks up first, in order
                "pickup_priority": list(getattr(p, "pickup_priority", None) or []),
                # AND WHY A CARD IS NOT PICKED UP: the labels it must carry one of; empty holds none
                "pickup_requires_any": list(getattr(p, "pickup_requires_any", None) or []),
            }
            for p in projects
        ]
    finally:
        _box_begun.reset(begun)
    return _list_answer(actor, rows)


class Toggle(BaseModel):
    enabled: bool


@app.post("/api/projects/{name}/enabled", dependencies=_AUTH)
async def set_enabled(name: str, body: Toggle, request: Request) -> dict:
    """Turn the framework on/off for a board — pickup only happens when enabled.

    A mapping onto the `enable` action (C-23), which is what makes the same switch reachable from
    Slack and from `beeverforge act` — #51 names "a human in Slack cannot enable a project" as one of the
    two live defects the missing layer caused."""
    outcome = await actions.perform("enable", by=_actor(request), project=name,
                                    enabled=body.enabled)
    _forget_box(name)
    _raise_unless_ok(outcome)
    return {"ok": True, "enabled": body.enabled, "message": outcome.message}


class RoundsToggle(BaseModel):
    rounds: str


@app.post("/api/projects/{name}/rounds", dependencies=_AUTH)
async def set_rounds(name: str, body: RoundsToggle, request: Request) -> dict:
    """Turn a project's scheduled rounds on or off, leaving its pickup as it is.

    A mapping onto the `project_set_rounds` action (C-23)."""
    outcome = await actions.perform("project_set_rounds", by=_actor(request), project=name,
                                    rounds=body.rounds)
    _raise_unless_ok(outcome)
    return {"ok": True, "rounds": outcome.data.get("rounds", body.rounds),
            "message": outcome.message}


def _memory_refusal(outcome) -> JSONResponse:
    """A memory row's refusal as `POST /api/act/{name}` answers one: the whole outcome, its status
    mapped from its code, and its sentence in `detail`."""
    return JSONResponse({"ok": False, "message": outcome.message, "code": outcome.code,
                         "data": dict(outcome.data), "detail": outcome.message},
                        status_code=_STATUS.get(outcome.code, 500))


class _Archive(FileResponse):
    """A project's memory archive, sent once: the file on the server is deleted when the send
    ends, however it ends.

    NOT A BACKGROUND TASK. Starlette runs a response's background only after the last chunk went
    out: a caller who went away mid-stream raised out of the send first, and the archive — every
    conversation of the project's, redacted or not — stayed on the server with nothing to remove
    it. `finally` runs on that path too. A FILE RESPONSE, read from disk a chunk at a time, NOT AN
    EVENT STREAM: it ends when the file does, so it needs none of `_event_stream`'s re-checks of
    the credential."""

    media_type = "application/gzip"

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            Path(self.path).unlink(missing_ok=True)


def _archive_response(written: Path, *, digest: str) -> _Archive:
    return _Archive(written, media_type="application/gzip", filename=written.name, headers={
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
        "X-Archive-Digest": digest})


@app.get("/api/projects/{name}/memory", dependencies=_AUTH, response_class=_Archive)
async def export_memory(name: str, request: Request) -> Response:
    """What the product role remembers about a project, as one archive streamed to the caller —
    the `project_memory_export` row's archive, deleted here once it is sent: the copy that leaves
    is the caller's, and none is left behind on the server."""
    outcome = await actions.perform("project_memory_export", by=_actor(request), project=name)
    if not outcome.ok:
        return _memory_refusal(outcome)
    return _archive_response(Path(str(outcome.data["path"])),
                             digest=str(outcome.data.get("digest") or ""))


#: The largest archive the panel takes in one request. A product's files are capped per file
#: (`attachments.MAX_BYTES_ENV`), not per product, so this is the deployment's to raise.
MEMORY_ARCHIVE_MAX_BYTES_ENV = "BEEVERFORGE_MEMORY_ARCHIVE_MAX_BYTES"


@app.post("/api/projects/{name}/memory", dependencies=_AUTH)
async def import_memory(name: str, request: Request, replace: bool = False) -> JSONResponse:
    """An archive `GET /api/projects/{name}/memory` streamed, sent back as this request's body and
    restored by the `project_memory_import` row — kept in the deployment's import folder only
    while the row reads it."""
    import uuid

    from beeverforge.product import memory_archive as carry

    try:
        limit = max(1, int(os.environ.get(MEMORY_ARCHIVE_MAX_BYTES_ENV) or 1 << 30))
    except ValueError:
        limit = 1 << 30
    box = carry.inbox()
    box.mkdir(parents=True, exist_ok=True)
    held = box / f"memory-{uuid.uuid4().hex}.tar.gz"
    fd = os.open(held, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        size = 0
        with os.fdopen(fd, "wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    return JSONResponse({"ok": False, "detail": f"the archive is larger than the "
                                         f"{limit} bytes this panel takes "
                                         f"({MEMORY_ARCHIVE_MAX_BYTES_ENV}) — import it from the "
                                         f"shell, `beeverforge project import-memory`"},
                                        status_code=413)
                out.write(chunk)
        outcome = await actions.perform("project_memory_import", by=_actor(request),
                                        project=name, archive=held.name, replace=replace)
    finally:
        held.unlink(missing_ok=True)
    if not outcome.ok:
        return _memory_refusal(outcome)
    return JSONResponse({"ok": True, "message": outcome.message, "code": outcome.code,
                         "data": dict(outcome.data)})


class NewProject(BaseModel):
    name: str
    repo_path: str
    #: UNSET, NOT `"github"` (ADR-0049 D2). A model default here is a door answering a question
    #: nobody asked it: the panel's form sends no kind, so every project registered from the panel
    #: was written as GitHub — a path on the operator's own disk included, which then reads as a
    #: repository on github.com that nobody owns. Empty means *derive it from the address*, which
    #: is what `doors.kind_for` is for, and an explicit kind still overrides.
    provider: str = ""
    repo: str | None = None
    board_owner: str | None = None
    board_number: str | None = None
    #: `axis.key=value` options for the axes at registration (#213): the same keys the option
    #: verbs take, so a first registration is one request.
    options: list[str] | None = None


# NO `_AUTH` HERE, AND THAT IS MEASURED. Every read on this panel is gated by `_panel_gate`, which
# asks the same identity provider and accepts the three credential shapes a browser has — Bearer,
# a same-origin COOKIE, `?token=`. `require_auth` reads the Authorization header alone, so the
# first version of this route (which carried it, out of habit) answered 401 to a cookie the
# middleware had just admitted: `/api/projects` 200 and `/api/address` 401 in the same page, with
# the form's reading silently blank. The mutation that removed `_AUTH` survived every test here —
# the middleware answers first — which is how the extra dependency turned out to be decoration
# that only cost something.
@app.get("/api/v1/card/{project}/{issue}/requester",
         **_reads(read_models.RequesterRecordRead),
         responses={404: {"model": read_models.Refusal,
                          "description": "No project of that name is registered."},
                    503: {"model": read_models.Refusal,
                          "description": "The requester record could not be read."}})
async def card_requester_read(project: str, issue: str, request: Request) -> dict:
    """Who asked for one card, from the record the core kept when it opened it — never from the
    card's text, which anybody who can edit the card can change. A card with no record answers
    `recorded: false` with the three fields null: it was opened by hand, or before the record
    existed."""
    _project_or_404(project)
    outcome = await actions.perform("card_requester", by=_actor(request), project=project,
                                    issue=issue)
    _raise_unless_ok(outcome)
    return dict(outcome.data)


@_read("/api/address", read_models.AddressRead)
def read_address(repo_path: str = "", repo: str = "", provider: str = "") -> dict:
    """What the door below would write for this address — the READING the panel's form asks for.

    THE FORM ASKED FOR GITHUB COORDINATES WHATEVER YOU TYPED (ADR-0049 slice 4c). `Repo
    (owner/name)` and a board owner/number sat under every path, including a directory on the
    operator's own disk that has no owner and no board — and a person who filled them because the
    form asked turned their own checkout into a hosted row, which is the one thing `kind_for` was
    moved into `doors.py` to stop.

    SO THE FORM ASKS THE RULE RATHER THAN CARRYING A COPY OF IT. A second implementation in
    JavaScript would be a fourth door — the three that write a row agree since 4a, and a fourth
    that only *shows* what they will do is exactly how a surface comes to promise what the door
    refuses. This route runs `foreign_host` and `kind_for` and nothing else; it writes nothing,
    reads no disk, and answers about the STRING it was handed.

      · `kind` — what every axis would be written as, `""` when the address is refused;
      · `coordinates` — whether `owner/name` and a board apply at all;
      · `refusal` — the door's own sentence, so the form can say it BEFORE the person fills in
        the rest of the modal rather than after.
    """
    try:
        foreign = doors.foreign_host(repo_path, provider=provider)
    except ValueError as exc:
        # A KIND NOBODY IMPLEMENTS, or a shipped kind claiming another's host. `foreign_host`
        # raises it for the command line to print; here it is the same refusal, read by a form.
        return {"kind": "", "coordinates": False, "refusal": str(exc)}
    if foreign:
        return {"kind": "", "coordinates": False, "refusal": doors.foreign_refusal(foreign)}
    kind = doors.kind_for(repo_path, repo=repo, provider=provider)
    # COORDINATES ARE A HOSTED IDEA. `local` names a path, and a path has no owner to name and no
    # board to number — D5's file beside the registry is the board. Anything else is on somebody's
    # host, where the repository has a name this deployment must be told.
    return {"kind": kind, "coordinates": kind != "local", "refusal": ""}


async def _converge_the_registered(body: NewProject, registered: actions.Outcome, *,
                                   by) -> list[dict]:
    """What `project init` does after registering, for the project just registered (#689): the
    catalogue's own steps (`catalog._project_init_steps`, not a second copy) and the project's
    rounds. EACH IS SAID AND NONE RAISES, so a step that fails leaves the project registered and
    the answer names it; each is idempotent, so a project that is set up is left as it is."""
    from beeverforge.util.causes import first_message

    try:
        ProjectRegistry().get(body.name)
    except KeyError:
        # NEVER REGISTERS: the steps below register a name nobody holds, and this door's one
        # registration is the row's.
        return [actions.step("project init", actions.STEP_FAILED,
                             f"{body.name} is not registered, so nothing was set up")]
    except Exception as exc:  # a registry that cannot be read: said, and the registration stands
        log.warning("could not read the registry to set up %s (%s)", body.name,
                    first_message(exc, limit=300))
        return [actions.step("project init", actions.STEP_FAILED,
                             f"project init: the registry could not be read "
                             f"({first_message(exc, limit=300)})")]
    # THROUGH THE ROW, NOT AROUND IT (the review of #815): `project_init` brings its own scope
    # check and audit line, as every door's write does; `reach_only` keeps it from making a
    # checkout this panel cannot see.
    reached = await actions.perform(
        "project_init", by=by, project=body.name, repo_path=body.repo_path, repo=body.repo or "",
        board_owner=body.board_owner or "", provider=body.provider or "", reach_only="true")
    steps = [s for s in (reached.data or {}).get("steps", []) if s["step"] != "register"]
    if not steps:
        return [actions.step("project init", actions.STEP_FAILED, reached.message)]
    try:
        if ProjectRegistry().get(body.name).rounds == "off":
            # SAID, NOT LEFT (the review of #815): a project whose rounds are off on this
            # deployment has none by design. Its pickup is not read (2026-12-13): the rounds
            # follow `rounds`, whatever `enabled` says
            steps.append(actions.step("schedules", actions.STEP_SKIPPED,
                                      f"schedules: {body.name}'s rounds are off on this "
                                      f"deployment, so none is scheduled"))
            return steps
        from beeverforge.runtime.temporal import schedule

        await schedule.schedule_project_rounds(body.name)
        steps.append(actions.step("schedules", actions.STEP_DONE,
                                  "the tech-lead, knowledge and card-question rounds are scheduled"))
    except Exception as exc:  # registered and set up: the round is said, and the boot reconciles
        log.warning("could not schedule %s's rounds (%s)", body.name, first_message(exc, limit=300))
        steps.append(actions.step("schedules", actions.STEP_FAILED,
                                  f"schedules: the engine said {first_message(exc, limit=300)}"))
    return steps


def _left(steps: list[dict]) -> list[dict]:
    """The steps left to the person: one that failed, or one skipped that `project init` run where
    the checkout is completes (`left`). A skip by design — a clone URL's manifest, a tracker that
    brings its own board, rounds that are off here — is said and is not left (#815's review)."""
    return [s for s in steps
            if s["state"] == actions.STEP_FAILED or (s["state"] == actions.STEP_SKIPPED
                                                     and s.get("left"))]


def _what_the_add_came_to(name: str, registered: str, steps: list[dict]) -> str:
    """The registration's sentence, then each step left to the person, by name, and the one
    command that completes it (#689)."""
    left = [s["said"] for s in _left(steps)]
    if not left:
        return registered
    return (f"{registered}; " + "; ".join(left)
            + f". `beeverforge project init {name}` completes what is left.")


# A MAPPING ONTO THE `project_add` ACTION (#741), and held to it: the row asks whose host the
# address is (#162), decides every axis (ADR-0049 D2) and writes the registry, and it is the
# installation's, so a credential scoped to the board or the product is refused it here as at
# `POST /api/act/project_add`. This door had its own copy of the first half and wrote only the
# tracker axis for a hosted address. What stays here is its own shape: the body it publishes, and
# 422 for an address that cannot be registered as written, as it always answered one. No
# docstring on purpose — it would be this route's description in the committed `openapi.json`.
@app.post("/api/projects", dependencies=_AUTH)
async def add_project(body: NewProject, request: Request) -> dict:
    outcome = await actions.perform(
        "project_add", by=_actor(request), project=body.name, repo_path=body.repo_path,
        provider=body.provider or "", repo=body.repo or "", board_owner=body.board_owner or "",
        board_number=body.board_number or "", options=list(body.options or []))
    _forget_box(body.name)
    if not outcome.ok:
        raise HTTPException(status_code=422 if outcome.code == actions.INVALID
                            else _STATUS.get(outcome.code, 500), detail=outcome.message)
    steps = await _converge_the_registered(body, outcome, by=_actor(request))
    failed = [s["step"] for s in steps if s["state"] == actions.STEP_FAILED]
    return {"ok": not failed, "changed": outcome.data["changed"], "failed": failed,
            "left": [s["step"] for s in _left(steps)], "steps": steps,
            "message": _what_the_add_came_to(body.name, outcome.message, steps)}


def _journal_jobs(actor: actions.Actor | None) -> list[dict]:
    jobs: list[dict] = []
    for p in ProjectRegistry().list():
        if not _visible(actor, p.name):
            continue
        d = project_log_dir(p)
        if not d.exists():
            continue
        for f in d.glob("*-events.jsonl"):
            evs = _read_events(f)
            if not evs:
                continue
            # tolerate a malformed event line — a single bad event must not 500 the grid
            state = next(
                (e.get("message") for e in reversed(evs) if e.get("kind") == "state"), "?"
            )
            pr = next(
                ((e.get("data") or {}).get("url") for e in reversed(evs)
                 if e.get("kind") == "pr" and (e.get("data") or {}).get("url")),
                None,
            )
            # THE TICKET, NOT ITS LAST PASS (#257). This took the most recent event carrying a
            # cost, and every agent pass emits its own — the executor's note, each `repair N`, the
            # review — so a job with one repair reported the repair alone. Measured on the
            # deployment that reported it: `Cost: $4.0265` on the pull request against
            # `cost_usd: 0.6126` here, for the same job.
            #
            # `None` WHEN NOBODY REPORTED, never `0.0`, which is the rule `_reported_cost` keeps
            # one module over: a harness that emits no price must read as unknown rather than as
            # free, or it wins every cost comparison this column exists to make.
            charged = [(e.get("data") or {}).get("cost_usd") for e in evs]
            charged = [c for c in charged if isinstance(c, (int, float))]
            cost = sum(charged) if charged else None
            jobs.append({
                "project": p.name, "issue": f.name.replace("-events.jsonl", ""),
                "state": state, "updated": evs[-1].get("ts", ""), "events": len(evs),
                "pr_url": pr, "cost_usd": cost,
            })
    jobs.sort(key=lambda j: j["updated"], reverse=True)
    return jobs


@_read("/api/jobs", read_models.JournalJobs)
def list_jobs(request: Request = None) -> object:
    actor = _request_actor(request)
    return _list_answer(actor, _journal_jobs(actor))


def _boxes_are_remote() -> bool:
    """Does this deployment run jobs on a machine the panel cannot see?

    ASKED OF THE BOX'S TRAITS, not of a vendor's cluster variable. It used to answer True for
    `BEEVERFORGE_FARGATE_CLUSTER` or a sandbox literally named `fargate` — the panel knowing one
    connector by heart, and blind to any other remote box. Now the deployment's box (the same
    `default_sandbox()` the worker uses, add-ons in view) answers `remote` for itself.

    AN UNKNOWN KIND ANSWERS FALSE, WITH A LINE. Measured before choosing: raising here turns every
    job page on a mistyped deployment into a 500, and the worker already refuses that kind by name
    the moment it tries to start a job — so the panel reads what it has locally and says why."""
    from beeverforge.adapters.sandbox.registry import installed_box_traits
    from beeverforge.runtime.temporal.io import default_sandbox

    kind = default_sandbox()
    try:
        return installed_box_traits(kind).remote
    except (ValueError, TypeError) as exc:
        # ValueError: a kind nobody installed. TypeError: an add-on whose row does not answer for
        # itself (`_check_row`) — the same configuration defect one layer in, and it was a 500 on
        # every job page while the unknown kind beside it was a warning.
        log.warning("this deployment's box %r is unknown (%s) — the panel reads local journals "
                    "only until it is corrected", kind, exc)
        return False


def _remote_tail(project: str, issue: str, *, quiet: bool = False):
    """The remote box's own event tail (`RemoteBox.tail`), or None SAID OUT LOUD.

    A remote deployment whose add-on is missing used to render an idle feed for ever: the tail's
    import failed, the failure was swallowed into `arns = []`, and an empty feed is what a quiet
    job looks like. The refusal from `remote_box` names the entry point that is absent, and it is
    logged as a WARNING because it is the deployment's configuration, not the weather.

    `quiet` is for a RETRY of a build that already warned (`_StreamTail`): the same line at
    DEBUG, so a stream that backs off does not say the same thing every time it tries again."""
    from beeverforge.adapters.sandbox.registry import remote_box
    from beeverforge.runtime.temporal.io import default_sandbox

    try:
        return remote_box(default_sandbox()).tail(project, issue)
    except Exception as exc:  # noqa: BLE001 — the panel shows what it has, and says why
        (log.debug if quiet else log.warning)(
            "the remote box's event tail cannot be built for %s#%s (%s) — the panel shows local "
            "events only", project, issue, exc)
        return None


class _StreamTail:
    """The remote tail of ONE event stream: built once, and when it cannot be built, retried on a
    bounded backoff with ONE warning.

    `job_stream` used to ask `_remote_tail` again on every tick while the build failed — a 3-second
    cadence, so a remote deployment missing its add-on (or its cluster variables) logged the same
    WARNING ~28,800 times per open card per day: the log-flood that reader's own comment condemns,
    now at a level somebody pages on. Measured by driving the generator: 5 builds and 5 warnings
    in 5 ticks.

    The schedule is in TICKS of the stream's own loop (one tick = one `fetch_new` cadence), not in
    seconds, so it can be asserted without a clock: retries at 2, 4, 8, … ticks apart, capped at
    `MAX_WAIT`. A build that succeeds after failures says so once at INFO, because the operator
    who read the warning deserves the other half of the story."""

    #: The longest a stream waits between two attempts, in ticks (~15 min at the 3 s cadence).
    MAX_WAIT = 300

    def __init__(self, project: str, issue: str) -> None:
        self.project, self.issue = project, issue
        self.tail = None
        self.failures = 0
        self.next_try = 0

    def get(self, tick: int):
        """The tail, or None — building it only when one is due."""
        if self.tail is not None:
            return self.tail
        if tick < self.next_try:
            return None
        self.tail = _remote_tail(self.project, self.issue, quiet=self.failures > 0)
        if self.tail is None:
            self.failures += 1
            self.next_try = tick + min(2 ** self.failures, self.MAX_WAIT)
        elif self.failures:
            log.info("the remote box's event tail for %s#%s is up after %d failed builds",
                     self.project, self.issue, self.failures)
        return self.tail


def _events(project: str, issue: str) -> list[dict]:
    """The job's events: the local journal, else the remote box's tail when — and only when — the
    box that wrote them is somewhere this panel cannot reach.

    The guard is not an optimisation. Without it, every request for a job that has simply not
    written its first event yet costs an import, a failed credential lookup and an `INFO` line
    saying the remote feed was unavailable. On a `docker compose` install that is every request,
    and a log full of alarms about a service the operator deliberately does not run teaches them
    that log lines are noise — the same cost a false alarm has anywhere else in this platform.

    A BOX THAT COULD NOT BE READ IS NOT A RUN THAT WROTE NOTHING (#298). Both ways of failing to
    reach the box — no tail could be built, or its read raised — returned the local journal, which
    on a remote deployment is `[]`, and the page drew that as "this run wrote no journal on this
    machine": a claim about the run, made out of a read that never landed. They raise
    `JournalUnreadable` now, which the route answers as a 503 in one sentence. `[]` is still the
    answer when the box was read and had nothing, or when no box is remote."""
    local = _read_events(events_file(ProjectRegistry().get(project), issue))
    if local or not _boxes_are_remote():
        return local
    tail = _remote_tail(project, issue)
    if tail is None:
        raise JournalUnreadable(
            f"could not read the box's journal for {project}#{issue}: the remote box's event tail "
            f"could not be built — the panel's log says why")
    try:
        return tail.fetch_new()
    except Exception as exc:  # noqa: BLE001 — the remote feed unreachable → said, never `[]`
        log.info("remote events unavailable for %s#%s (%s)", project, issue, exc)
        raise JournalUnreadable(
            f"could not read the box's journal for {project}#{issue} ({str(exc)[:160]})") from exc


class JournalUnreadable(RuntimeError):
    """A run's journal lives on a remote box, and the box could not be read (#298) — its own type,
    so the route can tell "could not look" from a defect, and answer it as a 503."""


# THE WORD IS OWNED BY ONE MODULE (#144). This file used to carry its own literal
# `_ATTENTION` set beside `view.ATTENTION_STATES`, and they had ALREADY DRIFTED: the
# view carried `awaiting_your_merge` and this did not. The route below asks `tv`,
# which it already holds — so there is no second name to edit, not even an alias.


@_read("/api/attention", read_models.JournalJobs)
async def attention(request: Request = None) -> object:
    """Jobs that need a human — the operator's inbox (A5). One place to see every
    on-hold / needs-refinement / paused / awaiting-approval job across projects.

    A job whose workflow is not running and whose ticket is closed has nothing left for a person
    (#651); it is read once per project, bounded, and a read that fails keeps the entry listed.

    THIS READ WRITES (#652): a job it drops because its ticket is closed gets its ending recorded
    — one `merged` event and ending row when the ticket's pull request merged, `closed` otherwise —
    so GET /api/attention is how those endings reach the metrics. The forge reads of the whole pass
    share one deadline inside this route's bound; a job it cuts off writes nothing and stays
    listed with a note."""
    # The engine's list, read where it costs no `temporalio` (#178): this route reads the JOURNAL
    # (`list_jobs()` here is this module's own), so it answers on an install without the extra.
    from beeverforge.api import attention as settling
    from beeverforge.floor.ladder import waits_on_a_person
    from beeverforge.runtime.temporal.vocabulary import ATTENTION_STATES

    actor = _request_actor(request)
    journal = _journal_jobs(actor)
    held = [j for j in journal if j.get("state") in ATTENTION_STATES]
    # THE JOURNAL IS NOT THE WHOLE LIST (#960). It holds the last state a pass WROTE, and a job
    # whose activity crashed past its retries wrote none: the workflow parks it as `on_hold` (a
    # self-heal or an operator wait) with the lane held, and the journal still says `running`.
    # `poller_pause` counts it in `in_flight`; this list did not show it, so nobody had a Skip or
    # a Resume for it. The engine's own word for "this live run waits on a person" is read too,
    # and an engine that cannot be asked adds nothing — the journal's list stands, as before.
    #
    # ASKED ONLY WHERE A JOB COULD EXIST: a job on a local box wrote its first line when it was
    # picked up, so an install with no journal at all has none to find, and serving the page there
    # must not cost the engine's client (`test_the_pages_words_cost_no_engine_import`). A remote
    # box writes its journal elsewhere, so there the engine is always asked.
    rows, complete = (await _running_rows(**_engines_cut(actor))
                      if journal or _boxes_are_remote() else (None, True))
    waiting = [r for r in rows or []
               if waits_on_a_person(r) and _visible(actor, r.get("project"))]
    if not held and not waiting:
        return _list_answer(actor, held)
    kept = await asyncio.to_thread(
        settling.settle, held, running=_running_set(rows, complete),
        closed_refs=_closed_refs_of, timeout=settling.TRACKER_TIMEOUT_S,
        ending=lambda job, within: settling.end_closed(
            job, project=_project_or_404(str(job.get("project"))), pr_status=_pr_status_of,
            timeout=min(within, settling.PR_STATUS_TIMEOUT_S))) if held else []
    out = _kept(_with_the_engines_answers(kept, waiting), actor)
    if not complete:
        # A FULL PAGE MAY HAVE LEFT A PARKED JOB OUT, and the list says so on every entry: what
        # was read is listed, never dropped, and no entry reads as the whole answer.
        out = [{**j, "note": j.get("note") or _INCOMPLETE} for j in out]
    return _list_answer(actor, out)


def _with_the_engines_answers(kept: list[dict], waiting: list[dict]) -> list[dict]:
    """`kept` with what the engine knows of each job it says waits, and the waiting jobs the
    journal does not list. The answers are `floor.ladder.answers_offered`'s, as on the inbox."""
    by_key = {(str(r.get("project")), str(r.get("issue"))): r for r in waiting}
    out = []
    for job in kept:
        row = by_key.pop((str(job.get("project")), str(job.get("issue"))), None)
        out.append(job if row is None else {**job, **_engine_entry(row)})
    out.extend({"project": r.get("project"), "issue": r.get("issue"), "state": r.get("state"),
                "updated": str((r.get("action") or {}).get("parked_at") or ""), "events": 0,
                "pr_url": (r.get("action") or {}).get("pr_url"), "cost_usd": None,
                **_engine_entry(r)} for r in by_key.values())
    return out


def _engine_entry(row: dict) -> dict:
    return {"need": row.get("need"), "options": row.get("options"),
            "reason": (row.get("action") or {}).get("note") or ""}


#: How many running workflows one read of the engine holds. A page this full may have left some out,
#: and a workflow left out would read as "not running" — so a full page is UNKNOWN, not complete.
_RUNNING_PAGE = 200


_INCOMPLETE = "the engine's list of live runs was too long to read whole — others may be missing"


async def _running_rows(**cut) -> tuple[list[dict] | None, bool]:
    """`(rows, complete)`: the engine's live workflows, read ONCE; `rows` is `None` when it could
    not be asked, and `complete` is `False` when a full page may have left some out."""
    try:
        tv, _addr, ns = _temporal()
        client = await asyncio.wait_for(tv.connect(), timeout=5)
        rows = await asyncio.wait_for(
            tv.list_jobs(client, ns, limit=_RUNNING_PAGE, query='ExecutionStatus = "Running"', **cut),
            timeout=5)
    except Exception as exc:  # unknown is said on each entry, not hidden
        logging.getLogger("beeverforge.panel").info("attention: engine unreadable: %r", exc)
        return None, True
    complete = len(rows) < _RUNNING_PAGE
    if not complete:
        logging.getLogger("beeverforge.panel").info("attention: a full page of running workflows")
    return [r for r in rows if r.get("status") == "running"], complete


def _running_set(rows: list[dict] | None, complete: bool) -> set[tuple[str, str]] | None:
    """`(project, issue)` of every live workflow, `None` when that is unknown: the engine could not
    be asked, or a full page may have left some out (a workflow left out would read as gone)."""
    if rows is None or not complete:
        return None
    return {(str(r.get("project")), str(r.get("issue"))) for r in rows}


def _pr_status_of(project: str, pr_url: str) -> str:
    """`merged` | `closed` | `open` for `pr_url` on `project`'s forge; RAISES when it cannot say."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.credentials import deployment_forge_token, forge_token_for

    proj = _project_or_404(project)
    forge = build_forge(proj, token=forge_token_for(proj) or deployment_forge_token(proj))
    return forge.pr_status(pr=pr_url)


def _closed_refs_of(project: str, refs: list[str], timeout: float) -> set[str] | None:
    """Which of `refs` are closed in `project`'s tracker — ONE batched read of those tickets' state
    (no bodies), ended within `timeout`; `None` when unreadable or the project is not registered."""
    from beeverforge.adapters.tracker.base import closed_among
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.credentials import deployment_tracker_token, tracker_token_for

    try:
        proj = _project_or_404(project)
    except HTTPException:
        return None
    token = tracker_token_for(proj) or deployment_tracker_token(proj)
    return closed_among(build_tracker(proj, token=token), refs, timeout)


def _verdict_of(read: dict, job: dict) -> dict:
    """This platform's own reading of the change a person is being asked about (#149).

    UNREADABLE IS A VALUE, NOT AN ABSENCE. A workflow that will not answer the query is usually one
    whose worker is gone; rendering that as "no review" would tell somebody at a merge gate that
    nothing checked their diff, which is a different and much worse claim than "I could not look".

    `read` IS WHAT `tv.review_verdicts` ANSWERED for the jobs on this screen, and `None` in it is a
    job that did not say inside the read deadline. This made the query itself, raw, once per call;
    the route below says what that cost.
    """
    from beeverforge.review import verdict as verdict_read

    wf_id = job.get("workflow_id")
    if not wf_id:
        return verdict_read.headline(None)
    # AND THE ENGINE WENT WITH IT (#178). This asked the workflow itself, which meant importing
    # `runtime.temporal.workflow` — a module that costs `temporalio` — on a route the panel serves
    # on an install without the extra. The read now happens once, in `tv.review_verdicts`, inside
    # `runtime/temporal/` where that import is at home; nothing here reaches the engine, so nothing
    # here has to be guarded against its absence. Do not put the query back at this line.
    raw = read.get(str(wf_id))
    if raw is None:
        return verdict_read.headline(None, unread=True)
    return verdict_read.headline(raw)


async def _stamp_the_acceptances(jobs: list[dict]) -> None:
    """THE REQUESTER'S "THAT'S IT" ON EVERY MERGE GATE A PERSON IS ASKED (#448 slice 3): `accepted`
    on each such job — who, on which head, and the one sentence (`accept.line`) — read from the
    platform's own store, once per project, off the event loop. Never raises: a gate shown without
    it is the gate as it was, and the reader logs why."""
    import asyncio

    from beeverforge.product.accept import at_the_gates

    found = await asyncio.to_thread(at_the_gates, jobs)
    for job, accepted in zip(jobs, found, strict=True):
        if accepted:
            job["accepted"] = accepted


@_read("/api/inbox", read_models.InboxRead)
async def inbox(request: Request = None) -> object:
    """THE single 'what needs a human right now' feed — one shape for every channel (panel,
    Slack, Telegram, curl). Each item is self-describing: `kind` says what to present, `options`
    (when present) are the executable choices, and `answer` tells the client exactly how to POST
    the reply. API-first foundation for the future chat bots: read this, present it, POST back."""
    tv, addr, ns = _temporal_or_503()
    try:
        client = await tv.connect()
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail=f"durable engine unreachable: {str(exc)[:150]}"
        ) from exc
    from beeverforge.floor.ladder import UNREAD, answers_offered, need_kind, waits_on_a_person

    out: list[dict] = []
    waiting: list[tuple[dict, dict]] = []  # (the job, its item's `review`), filled after the loop
    actor = _request_actor(request)
    jobs = _kept(await tv.list_jobs(client, ns, **_engines_cut(actor)), actor)
    await _stamp_the_acceptances(jobs)
    for j in jobs:
        # WHETHER IT ASKS AT ALL IS THE ENGINE'S ANSWER, read once (#339); the branches below
        # decide only what can be answered. The generic branch tested `state` alone, and a run's
        # state outlives the run: a stopped job whose ticket a later run merged kept asking here
        # with `resume` and `skip`, both refused by an engine with nothing live to signal, while
        # its own row said `attention: false` and the floor said Armed. Driven through the real
        # `view.list_jobs` with both runs listed (2026-10-01): one such item before this line,
        # none after, and the live run of the same ticket still listed when there is one.
        if j.get("unread"):
            # WHETHER IT WAITS IS WHAT NOBODY COULD ASK (#145), and a feed that left it out would
            # say that nothing needs anybody. An item with no `answer`: there is nothing to POST.
            out.append({"project": j.get("project"), "issue": j.get("issue"),
                        "title": j.get("title"), "state": j.get("state"), "kind": UNREAD,
                        "note": tv.DID_NOT_ANSWER, "options": []})
            continue
        if not waits_on_a_person(j):
            continue
        state, act = j.get("state"), (j.get("action") or {})
        items_before = len(out)
        # WHAT THIS PLATFORM'S OWN REVIEWER FOUND, on the one screen where somebody is deciding
        # (#149). It was computed at the REVIEW station, published by a query, and shown nowhere
        # near the gate — so a pull request the review REJECTED and one it approved produced
        # byte-identical cards, and the pilot found out only by asking the tech-lead in words.
        # Read HERE rather than in `list_jobs`: it is one query RPC per item and the inbox is, by
        # construction, only the jobs that need a person.
        #
        # …WHICH WAS TRUE OF THE COMMENT AND NOT OF THE CODE. This line awaited the query for
        # EVERY listed job, before any branch below had decided the job is an item, and one job
        # after another. A query is answered by a WORKER: measured 2026-09-19 on a dev server,
        # four completed jobs that need nobody, with no worker polling, took **116.0 s** to
        # answer `[]` (four times the SDK's own 30 s), and the list's limit is fifty. So the item
        # is built first, around a `review` that is still empty, and the jobs that BECAME items
        # are asked together below the loop, inside one read deadline.
        review: dict = {}
        base = {"project": j.get("project"), "issue": j.get("issue"), "title": j.get("title"),
                "state": state, "note": act.get("note") or "", "pr_url": act.get("pr_url"),
                # STRUCTURED AND RENDERED, both: a client that wants to lay it out itself has the
                # findings, and one that just prints gets a sentence nobody had to compose.
                "review": review,
                # WHEN IT WAKES BY ITSELF, and when it was parked (#140). Every channel could say
                # a job was paused and none could say until when, so a 30-minute backoff and a job
                # nobody will ever resume read identically. `wakes_at` is `None` for a park that
                # holds until a human answers — which is a real answer, not a missing one.
                "parked_at": act.get("parked_at"), "wakes_at": act.get("wakes_at"),
                # The vendor's own claim, kept apart from ours on purpose: this workflow refuses
                # to obey it (see `_pause_backoff`), so no reader may present it as the wake-up.
                "retry_at": act.get("retry_at")}
        act_url = f"/api/temporal/act/{j.get('project')}/{j.get('issue')}"
        # THE WORD AND THE CHOICES COME FROM THE FLOOR (#164, #783), the same two the job's own row
        # carries; the branches below decide only HOW each is answered, which is this endpoint's
        # own knowledge. Two vocabularies for "why does this need a person" is two answers about
        # one job — measured, they disagreed on `rate_limit` and on which of `wedged`/`decision`
        # wins.
        kind = need_kind(j)
        offered = answers_offered(j)
        if act.get("decision"):  # a design/process decision with concrete options
            out.append({**base, "kind": kind, "decision": act["decision"],
                        "answer": {"method": "POST", "url": act_url,
                                   "body": {"action": "resume", "choice": "<option key>"}}})
        elif state == "awaiting_your_merge":  # a PR the human must answer (#68)
            # A QUESTION WITH EXECUTABLE OPTIONS, not prose. This used to answer
            # {"how": "review + merge the PR, then it lands on its own"} — which was true and
            # useless: it sent the reader to github.com, which is the work this product exists to
            # remove, and "then it lands on its own" was not even accurate, because the human path
            # never self-heals. Which answers it takes is `floor.ladder.answers_offered`'s.
            out.append({**base, "kind": kind,
                        "options": offered,
                        # THE REQUESTER'S "THAT'S IT", where the person merging decides (#448 slice
                        # 3): who accepted, on which head — absent when nobody has
                        **({"accepted": j["accepted"]} if j.get("accepted") else {}),
                        "answer": {"method": "POST",
                                   "url": "/api/act/<merge|adjust|address|discard|review>",
                                   "body": {"params": {"project": j.get("project"),
                                                       "issue": j.get("issue"),
                                                       "instruction": "<adjust only>"}}}})
        elif state == "awaiting_prod_approval":  # a prod release gate
            # AN APPROVAL THE WORKER REFUSED is said here, on every channel: the panel told the
            # person it was delivered, and the gate went on waiting (`gate_seal`).
            refused = j.get("refused") or ""
            look = j.get("look")
            out.append({**base, "kind": kind, "look": look,
                        "note": (f"your approval was not acted on — {refused}" if refused
                                 else _looked_at_note(look)),
                        "answer": {"method": "POST",
                                   "url": f"/api/temporal/approve/{j.get('project')}/{j.get('issue')}"}})
        elif state == "paused":  # rate-limited — auto-resumes, but retry/skip are available
            out.append({**base, "kind": kind, "answer": {"method": "POST", "url": act_url,
                        "body": {"action": "resume | skip"}}})
        elif j.get("wedged"):
            # A JOB THAT IS RUNNING AND CANNOT MOVE (#140). Its `state` is `running`, so it
            # matched none of the branches above and none of `_ATTENTION` — a wedged job produced
            # ZERO inbox items. It was visible only to somebody looking at that one project's page
            # in the panel, and invisible to Slack, to `/api/inbox` and to every other channel, on
            # the one surface whose whole job is "does anything need me?".
            #
            # It holds its place in the lane while it sits there (it waits for no person,
            # ADR-0065), so nothing else starts either: the quietest way for a factory to stop.
            out.append({**base, "kind": kind,
                        "note": act.get("note") or ("it has been running for hours with no gate "
                                                    "and no park — nothing left can advance it"),
                        "options": offered,
                        "answer": {"method": "POST", "url": "/api/act/stop",
                                   "body": {"params": {"project": j.get("project"),
                                                       "issue": j.get("issue"),
                                                       "reason": "<why>"}}}})
        elif state in tv.ATTENTION_STATES:  # a generic impediment — resume (retry) or skip (set the card aside)
            out.append({**base, "kind": kind,
                        "options": offered,
                        "answer": {"method": "POST", "url": act_url,
                                   "body": {"action": "resume | skip"}}})
        if len(out) > items_before:
            waiting.append((j, review))
    # EVERY ITEM SHARES ITS `review` WITH `base` (`{**base}` copies the reference), so filling it
    # here fills it on the item. One job that does not say is UNREADABLE on its own card, and the
    # rest of the inbox still goes out.
    read = await tv.review_verdicts(client, [j for j, _review in waiting])
    for j, review in waiting:
        review.update(_verdict_of(read, j))
    return _list_answer(actor, out)


def _looked_at_note(look: dict | None) -> str:
    """The production gate's note: what was verified before it and where to look; `""` when the
    job could not be asked. A run that did not say whether the stage was verified claims neither."""
    if not look:
        return ""
    stage, url, verified = look.get("stage"), look.get("url"), look.get("verified")
    where = f"look at {stage} at {url}" if stage and url else (
        f"the project declares no address for {stage}" if stage else "")
    if verified:
        said = f"{stage} was verified"
    else:
        said = "no stage was verified before this approval" if verified is False else ""
    return "; ".join(part for part in (said, where) if part)


@_read("/api/budget", read_models.BudgetRead)
def api_budget(request: Request = None) -> dict:
    """The API budget of the trackers this deployment reads — one row per credential, plus the
    ONE row a single sentence renders (`summary`), so the panel can SHOW when the engine is
    throttled — no more 'nothing is happening' with no reason.

    IT WAS `/api/github/ratelimit`, a vendor-named route that ran `gh` for every deployment and
    answered `remaining: null` for BOTH "unreadable" and "this vendor has no budget". Every row
    now carries a `state` — `ok | low | unread | not_reported` — so a Jira deployment is told the
    truth ("no budget on this vendor") instead of a probe failure, and a broken `gh` on a GitHub
    deployment is told `unread` instead of nothing. Read through `beeverforge.floor`, the same
    definition `/api/floor` judges by; this route only renders it."""
    from beeverforge.floor.reading import budget_summary, budgets

    actor = _request_actor(request)
    rows = budgets()
    if actor is not None and actor.projects is not None:
        kept = []
        for row in rows:
            names = [name for name in row.get("projects") or [] if name in actor.projects]
            if names:
                # a probe's error text may name the repository it was asked with, which can be
                # another project's that shares the credential
                kept.append({**{k: v for k, v in row.items() if k != "error"},
                             "projects": names})
        rows = kept
    answer = {"summary": budget_summary(rows), "rows": rows}
    answer.update(_confined_field(actor))
    return answer


def _project_or_404(project: str) -> Project:
    """The registered project — or a 404 in ONE sentence, for every route that takes `{project}`.

    THE FIFTH ROUTE FORGOT (#204). `registry.get` refuses a name it does not hold with a
    `KeyError`, and four routes each caught it by hand, in three spellings — `no project called
    'x'`, `no project called 'x' here`, `no project named 'x' in this deployment`. `promote_info`
    caught only `FileNotFoundError`, so the production-approval dialog was told "500 Internal
    Server Error" about a project somebody had renamed while a card waited for its approval, and
    the page printed that as the panel's own fault. A route that needs the project asks here; the
    sweep in `tests/test_a_project_nobody_registered_is_never_a_500.py` calls every `{project}`
    route with a name nobody registered, so the next one cannot forget quietly.

    NOT THE ACTION LAYER'S SENTENCE, which also lists what IS registered (`catalog._project`).
    That roster is the remedy for a typo in a command somebody typed. These routes are reached by
    a page or a stale bookmark — there is no typo to correct, and the sentence two of the four
    already gave says all there is to say."""
    try:
        return ProjectRegistry().get(project)
    except KeyError:
        raise _no_such_project(project) from None


def _no_such_project(project: str) -> HTTPException:
    """The house 404 for `project`, in its one sentence — also what a product read answers for a
    project with no product role (#988), so a product credential cannot tell a registered project
    the product area does not reach from one nobody registered (the gate's rule for the board,
    `_the_product_owners_board`)."""
    return HTTPException(status_code=404, detail=f"no project named {project!r} in this deployment")


#: THE DONE COLUMN IS ONE READ FOR BOTH BOARDS (T5, `floor/delivered.py`): its bounds and its
#: window are named here as they always were, for the readers that import them from this module.
from beeverforge.floor.delivered import (  # noqa: E402, F401 — re-exported where they always were
    DELIVERED_SHOWN_AT_MOST,
    DELIVERED_SHOWN_DAYS,
    closed_beside,
    delivered_in_record,
    done_of,
    done_window,
)


@_read("/api/board/{project}", read_models.BoardRead, refusals={404: _NO_SUCH_PROJECT})
def board_view(project: str, card: str = "", pr: str = "", done: str = "",
               done_offset: int = 0) -> dict:
    """This project's board, through the ports — one read, for every kind (ADR-0049 D6).

    ONE ROUTE, AND THE REASON IS THE THREE-SECOND TICK. The panel already polls the floor; a board
    that fanned out into a request per column, or per card, would multiply that against somebody's
    hosted API every time an operator left the overlay open. So this is opened on demand, answers
    the whole board, and takes an optional `card` for the one card a person actually opened.

    IT COMPARES NO PROVIDER KIND, which is the panel's standing rule. What differs between a board
    in a file on this machine and a board behind somebody's API is how often it may be re-read, and
    that is the ROW's answer (`Watchable.poll_seconds`), not a name this surface matches on. A row
    that does not implement it is simply not watched.

    THE THREE ANSWERS TRAVEL. `None` for the columns or the cards means the board could not be
    read, `[]`/`{}` means it was read and is empty, and the page renders those differently — the
    distinction the whole read side is built on, and the one a surface destroys by being helpful.

    DONE HOLDS WHAT WAS DELIVERED, NOT ONLY WHAT IS STILL OPEN (#500). Every row closes a card the
    factory delivers, so the open cards alone left Done empty; the recent cards closed as delivered
    are read back into it (`floor/delivered.py`), and the same card, drawn the same way, opens on the
    closed card's controls and moves through the same `card_move` as any other.

    EACH COLUMN ARRIVES WITH ITS STAGE (#229), and the board with the names of its queue and its
    backlog (`column_view`), so a screen never reads a stage out of a name.
    """
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board.base import Watchable, column_view, shown_columns
    from beeverforge.adapters.tracker.parse import requester_fields, requirement_field
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.areas import area_fields
    from beeverforge.credentials import deployment_tracker_token, tracker_token_for

    proj = _project_or_404(project)
    token = tracker_token_for(proj) or deployment_tracker_token(proj)
    board = build_board(proj, token=token)
    tracker = build_tracker(proj, token=token)
    if board is None:
        # A DEPLOYMENT CAN RUN ON TICKETS ALONE, which is a first-class answer on this axis and not
        # an error: the page says so instead of showing an empty board somebody will try to drag on.
        return {"project": proj.name, "columns": None, "cards": None, "poll_seconds": None,
                "board": False, "card": None, **column_view(proj, None, None)}

    # THE PLACEMENT FIRST: a GitHub row learns the column names from the read that places the
    # cards, so asking for the names afterwards costs nothing (#591).
    placed = shown_columns(board)
    names = board.column_names()
    # THE OPEN CARD IS READ BESIDE THE LISTS, not after them (#948): its body and its thread are
    # two more requests to a hosted tracker, and nothing in either list depends on them
    reading = None
    if (wanted := (card or "").strip()):
        reading = beside(lambda: _card_detail(tracker, wanted, project=proj, board=board,
                                              placed=placed))
    # A BOARD READ THAT FOUND NO COLUMNS IS NOT AN EMPTY BOARD (#689): nothing can be placed on it,
    # and a page that drew it drew nothing to say why. It answers as a board that could not be
    # read does — `columns`/`cards` `None` — with the sentence that says what makes the columns.
    columnless = names == []
    # DONE SAYS ITS WINDOW AND THE TOTAL (T5): "19 delivered in the last 14 days, 53 in
    # all", and `done=all` pages through every delivered card, newest first
    everything = (done or "").strip().lower() == "all"
    offset = max(0, int(done_offset or 0))
    # SO ARE THE CLOSED CARDS, AND THE RELATIONS OF THE CARDS SHOWN HERE LAST TIME (#948)
    drawn = placed is not None and not columnless
    closed = closed_beside(tracker, everything=everything, offset=offset) if drawn else None
    related = _relations_beside(proj.name, tracker) if drawn else None
    summaries = tracker.list_tickets(state="open")
    # A BOARD READ IN PART IS DRAWN AND SAYS IT IS ONE (`contracts/in_part.py`)
    from beeverforge.contracts.in_part import why_in_part

    part = why_in_part(summaries) or why_in_part(placed)
    cards = None
    windows = None
    if placed is not None and summaries is not None and not columnless:
        # THE BOARD SAYS WHERE, THE TRACKER SAYS WHAT. Two ports, one row on the page, and the seam
        # stays visible: a card the board does not place is still listed, with no column, because
        # dropping it would hide work from the person looking for it.
        #
        # AND WHO ASKED FOR IT (#904), from the body this same read returned: a consumer whose rule
        # depends on the requester read every card again, one at a time, to learn it.
        cards = [{"ref": s.ref, "column": placed.get(s.ref, ""), "title": s.title,
                  "labels": list(s.labels or []), "updated_at": s.updated_at or "",
                  **requester_fields(s.body), **requirement_field(s.body),
                  **_relations_of(s)}
                 for s in summaries]
        # AND THE AREAS IT IS EXPECTED TO TOUCH (#1162), from the same body: no read of its own
        for card_, s in zip(cards, summaries, strict=True):
            card_.update(area_fields(s.body, getattr(proj, "language", None)))
        # IN THE BOARD'S OWN ORDER (#512), which the page draws each column in. The tracker lists
        # the most recently updated card first, so on the local board a queue confirmed as #3, #1
        # was drawn #1, #3 while the poller picked #3. `columns()` comes in the board's order —
        # the order `items_in_status` serves — and nothing is sorted here beyond following it: a
        # hosted row keeps the order it returns. A card the board does not place keeps its place
        # after the ones it does.
        order = {ref: at for at, ref in enumerate(placed)}
        cards.sort(key=lambda c: order.get(c["ref"], len(order)))
        # ONE READ FOR BOTH BOARDS (`floor/delivered.done_of`), the product area's too; a list that
        # could not be read gives no window for Done, never a zero
        delivered, window = done_of(proj, board, tracker, placed=placed, names=names,
                                    shown={c["ref"] for c in cards}, everything=everything,
                                    offset=offset, asked=closed)
        cards += delivered
        windows = {} if window is None else {"done": window}
        _with_relations(cards, tracker, related)
        if not everything:
            _SHOWN[proj.name] = [c["ref"] for c in cards]

    detail = None if reading is None else reading.result()

    proposal = None
    if (asked := (pr or "").strip()):
        proposal = _pr_detail(proj, asked)

    return {
        "project": proj.name,
        "columns": None if columnless else names,
        **column_view(proj, board, None if columnless else names),
        "cards": cards,
        "windows": windows,
        # The row's own answer, or nothing. `getattr` is not used here: the protocol is the
        # question, and `isinstance` is how a row answers it.
        "poll_seconds": board.poll_seconds() if isinstance(board, Watchable) else None,
        "board": True,
        "card": detail,
        "pr": proposal,
        **({"why": f"{proj.name}'s board has no columns, so no card can be placed on it — "
                   f"`beeverforge project init {proj.name}` creates them"} if columnless
           else {"why": f"this is a part of {proj.name}'s board: {part}"} if part else {}),
    }


#: The children one card of a board read names; `children_more` says there are others.
CHILDREN_SHOWN_AT_MOST = 100


#: The cards each project's board showed last: only which cards to ask the relations of, ahead of the
#: lists that say which are there now.
_SHOWN: BoundedDict[str, list[str]] = BoundedDict(256)


def _bulk_relations(tracker, refs: list[str]) -> dict | None:
    from beeverforge.adapters.abilities import TRACKER

    try:
        return TRACKER.ask(tracker, "relations_of")(refs)
    except Exception:  # noqa: BLE001 — the port promises not to raise; the cards stand
        log.warning("a tracker raised reading its cards' relations", exc_info=True)
        return None


def _relations_beside(name: str, tracker) -> tuple[list[str], Future] | None:
    """The relations of the cards this board showed last time, asked while it lists the ones it has
    now: on a hosted tracker that read is as long as the lists, and what it needed of them is nearly
    always what it already knew. A tracker whose whole read is cheap is asked once, at the end."""
    from beeverforge.adapters.abilities import TRACKER
    from beeverforge.adapters.tracker.base import whole_read_is_cheap

    refs = _SHOWN.get(name)
    if (not refs or whole_read_is_cheap(tracker)
            or not callable(TRACKER.ask(tracker, "relations_of"))):
        return None
    return refs, beside(lambda: _bulk_relations(tracker, refs))


def _with_relations(cards: list[dict], tracker, asked: tuple[list[str], Future] | None = None
                    ) -> None:
    """Complete each card's relations from the tracker's one bulk relation read (#510), where its
    row has one (`ReadsRelations`). `relations_read: false` says the tracker could not answer for
    the card: what the list did not carry is then `null`, unknown, never "none". `asked` is what
    `_relations_beside` began: only the cards it did not name are asked for here."""
    from beeverforge.adapters.abilities import TRACKER
    from beeverforge.contracts.refs import canonical_ref

    ask = TRACKER.ask(tracker, "relations_of")
    found: dict | None = {}
    if callable(ask) and cards:
        known = asked[1].result() if asked else None
        named = set(asked[0]) if known is not None else set()
        left = [card["ref"] for card in cards if card["ref"] not in named]
        more = _bulk_relations(tracker, left) if left else {}
        found = None if known is None and more is None else {**(known or {}), **(more or {})}
    for card in cards:
        more = (found or {}).get(card["ref"])
        card["relations_read"] = not callable(ask) or more is not None
        if more is not None:
            # the relation read names the repository, the list may give a bare number
            card["parent"] = canonical_ref(more.parent) or card["parent"] or None
            for name in ("children", "depends_on"):
                card[name] = list(dict.fromkeys(
                    [*card[name], *filter(None, map(canonical_ref, getattr(more, name)))]))
        card["children_more"] = (bool(more and more.children_more)
                                 or len(card["children"]) > CHILDREN_SHOWN_AT_MOST)
        card["children"] = card["children"][:CHILDREN_SHOWN_AT_MOST]
        if not card["relations_read"]:
            card["children"] = card["children"] or None
            card["depends_on"] = card["depends_on"] or None
            card["children_more"] = None


def _relations_of(summary) -> dict:
    """A card's `parent`, `children` and `depends_on` from the bulk read's summary (#510): refs
    alone, empty when the card has none or the row does not know them. The dependencies the row
    did not carry are read from the body the same read returned, never asked card by card."""
    from beeverforge.adapters.tracker.parse import depends_on_fields
    from beeverforge.contracts.refs import canonical_ref

    def refs(values) -> list[str]:
        out: list[str] = []
        for value in values or ():
            ref = canonical_ref(value)
            if ref and ref not in out:
                out.append(ref)
        return out

    deps = refs(getattr(summary, "depends_on", None))
    if not deps:
        deps = list(depends_on_fields(getattr(summary, "body", "") or "",
                                      str(getattr(summary, "ref", "") or ""))["depends_on"])
    parent = canonical_ref(getattr(summary, "parent", "") or "")
    return {"parent": parent or None,
            "children": refs(getattr(summary, "children", None)),
            "depends_on": deps}


def _pr_detail(project, ref: str) -> dict:
    """One pull request, for its own page (ADR-0049 D4/D6).

    THROUGH THE FORGE PORT, so this page renders a GitHub pull request as readily as one that
    lives in a file — `pr_body`, `pr_diff` and `pr_status` are the port's, and the last two keep
    their `None` for *could not look*.

    THE REFUSAL IS WHY THIS PAGE EXISTS AT ALL. When a merge is refused the person needs the words
    the forge used, not this platform's paraphrase: git names the file that is in the way, and the
    reader is standing in the repository it is about. A row that has none answers `""`, which is
    the honest answer for every hosted vendor."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.credentials import deployment_forge_token, forge_token_for

    forge = build_forge(project, token=forge_token_for(project) or deployment_forge_token(project))

    def _ask(what, *, default=None):
        try:
            return what()
        except Exception:  # noqa: BLE001 — a page must never take the cockpit down
            log.info("the pull-request page could not read %r on %s", ref, project.name,
                     exc_info=True)
            return default

    state = _ask(lambda: forge.pr_status(pr=ref), default="")
    return {
        "ref": ref,
        "state": state,
        "readable": bool(state),
        "body": _ask(lambda: forge.pr_body(pr=ref)),
        "diff": _ask(lambda: forge.pr_diff(pr=ref)),
        # THE PORT DOES NOT CARRY THESE, AND THAT IS WHY THEY ARE ASKED DEFENSIVELY. A forge whose
        # pull requests live in a file can hand back the review events it recorded and the sentence
        # it wrote; every hosted row answers neither, and the page renders what it has.
        #
        # A READ THAT RAISED IS `None`, NOT `[]` (#298). `[]` is drawn as "no review recorded on
        # this pull request" — a claim about the pull request, made out of a read that never
        # landed, on a page the board's own tick re-reads every few seconds.
        "events": _ask(lambda: FORGE.ask(forge, "pr_events", lambda **_: [])(pr=ref), default=None),
        "refused": _ask(lambda: FORGE.ask(forge, "pr_refusal", lambda **_: "")(pr=ref), default=""),
        # WHETHER THIS PAGE MAY LAND IT ITSELF (ADR-0049 D9). The Merge on a card answers the
        # DURABLE gate — the job is parked inside its merge watch and the engine is holding it —
        # and a pull request that no job is waiting on has no gate to answer: one `beeverforge
        # run`, one `poll` on a machine with no engine, or a card whose job ended at `pr_open`.
        # For THIS forge the fast-forward is the whole act, so the page offers it directly; for a
        # hosted row it is not, because the merge there is the workflow's — CI, the promotion
        # chain and the gate all live on the other side of it.
        "can_merge_here": (getattr(getattr(project, "forge", None), "kind", "") == "local"
                           and state == "open"),
    }


def _opened_by_product(body: str) -> str:
    from beeverforge.product.authoring import filed_by_the_product_role

    return filed_by_the_product_role(body)


def _card_thread(tracker, ref: str):
    """The tracker's comments for one card, or None when reading them raised — the same
    `None` the port gives when it could not look, never a 500 for the card's own page."""
    try:
        return tracker.comments(ref)
    except Exception:  # noqa: BLE001 — an unreadable thread is an answer, not a 500
        log.info("could not read the comments on %r — the thread is unreadable", ref,
                 exc_info=True)
        return None


def _card_detail(tracker, ref: str, *, project=None, board=None,
                 placed: dict | None = None, with_comments: bool = True) -> dict:
    """One card's body and thread — the drawer's read.

    `comments` KEEPS ITS THREE ANSWERS all the way to the browser: `None` could not be read, `[]`
    nobody has commented. The page renders those differently on purpose, because the reader of a
    thread is deciding whether something has already been tried, and an unreadable thread shown as
    an empty one is how it concludes nobody has looked.

    WITH `with_comments=False` THE THREAD IS NOT INLINED: the answer carries `comments_count`
    instead, so one card's answer is bounded by its body and not by its thread; the comments are
    read in pages from their own route (`card_comments`).

    WITH `project`, WHAT THE CARD'S CONTROLS DO (#384): whether the factory has taken it up,
    whether this tracker removes or only closes, and the words — in the project's language — for
    "Close card", "Remove from the board", their confirmations and the sentence under the card.
    Asked of `catalog.card_view`, which the product view's read asks too, so the two surfaces
    describe one card the same way."""
    reading = beside(lambda: _card_thread(tracker, ref))
    try:
        ticket = tracker.get_ticket(ref)
    except Exception:  # noqa: BLE001 — a card that cannot be read is an answer, not a 500
        log.info("the board could not read card %r — the page says so", ref, exc_info=True)
        return {"ref": ref, "readable": False, "body": "", "title": "",
                "comments" if with_comments else "comments_count": None}
    thread = reading.result()
    controls = {}
    if project is not None:
        from beeverforge.actions.catalog import card_view
        from beeverforge.contracts.refs import canonical_ref

        column = None if placed is None else (placed.get(canonical_ref(ref)) or "")
        controls = card_view(project, tracker, board, ref,
                             opened_by=_opened_by_product(getattr(ticket, "raw", "") or ""),
                             column=column, state=getattr(ticket, "state", "") or "open")
    detail = {
        **controls,
        "ref": ref,
        "readable": True,
        # WHETHER IT IS STILL OPEN (#150). The drawer offers Close on an open card and Reopen on a
        # closed one, and until this field existed the page could not tell them apart — it would
        # have had to offer both and let the tracker refuse one, which is a button that cannot work.
        "state": getattr(ticket, "state", "") or "open",
        # WHO MAY CHANGE IT (#150). A card the product role opened is the product owner's, and the
        # drawer shows no EDIT the row would refuse. Its close and removal go through the product
        # role's own path since #384, so the drawer offers both and says so (`words.note`).
        "opened_by_product": _opened_by_product(getattr(ticket, "raw", "") or ""),
        "title": ticket.title,
        "body": getattr(ticket, "raw", "") or "",
    }
    if with_comments:
        detail["comments"] = None if thread is None else [
            {"author": c.author, "body": c.body, "created_at": c.created_at} for c in thread]
    else:
        detail["comments_count"] = None if thread is None else len(thread)
    return detail


#: How many comments one page of `/api/v1/cards/{project}/{ref}/comments` carries, and the most one
#: caller may ask for.
CARD_COMMENTS_PAGE = 50
CARD_COMMENTS_PAGE_MAX = 200

#: What both card reads may refuse with, described on the versioned routes.
_CARD_READ_REFUSALS = {
    400: {"model": read_models.Refusal, "description":
          "the reference is not a ticket reference, or a cursor or limit this read did not give"},
    404: {"model": read_models.Refusal, "description": "no project of that name in this deployment"},
}


def _card_project_and_ref(project: str, ref: str):
    """`(project, ref, token)` for the card reads: the registered project, the reference as the
    action layer cleans it (`_clean_ref`), and the tracker token — or a 404/400 refusal."""
    from beeverforge.actions import _clean_ref
    from beeverforge.credentials import deployment_tracker_token, tracker_token_for

    proj = _project_or_404(project)
    clean, problem = _clean_ref(ref)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    return proj, clean, tracker_token_for(proj) or deployment_tracker_token(proj)


@app.get("/api/v1/cards/{project}/{ref}/comments", **_reads(read_models.CardCommentsRead),
         responses=_CARD_READ_REFUSALS)
def card_comments(project: str, ref: str, cursor: str = "", limit: int = CARD_COMMENTS_PAGE) -> dict:
    """One page of a card's thread, oldest first — the separate read the card answer's
    `comments_count` points at. `cursor` is the `next_cursor` of the page before; an unknown
    cursor or a limit outside 1..200 is a 400. The card's reference is cleaned as the action layer
    cleans it, so this and an action on the card name one card."""
    from beeverforge.adapters.tracker.registry import build_tracker

    proj, clean, token = _card_project_and_ref(project, ref)
    if limit < 1 or limit > CARD_COMMENTS_PAGE_MAX:
        raise HTTPException(status_code=400, detail=(
            f"limit must be between 1 and {CARD_COMMENTS_PAGE_MAX}, got {limit}"))
    offset = 0
    if cursor:
        if not cursor.isdigit():
            raise HTTPException(status_code=400, detail=(
                f"that cursor is not one this read gave: {cursor!r}"))
        offset = int(cursor)
    tracker = build_tracker(proj, token=token)
    try:
        tracker.get_ticket(clean)
    except Exception:  # noqa: BLE001 — a card that cannot be read is an answer, not a 500
        log.info("could not read card %r for its comments", clean, exc_info=True)
        return {"ref": clean, "readable": False, "comments": None, "total": None,
                "next_cursor": ""}
    thread = _card_thread(tracker, clean)
    if thread is None:
        return {"ref": clean, "readable": True, "comments": None, "total": None,
                "next_cursor": ""}
    total = len(thread)
    if cursor and not (0 < offset < total):
        raise HTTPException(status_code=400, detail=(
            f"that cursor is not one this read gave: {cursor!r}"))
    page = thread[offset:offset + limit]
    after = offset + len(page)
    return {
        "ref": clean,
        "readable": True,
        "comments": [{"author": c.author, "body": c.body, "created_at": c.created_at}
                     for c in page],
        "total": total,
        "next_cursor": str(after) if after < total else "",
    }


@app.get("/api/v1/cards/{project}/{ref}", **_reads(read_models.CardRead),
         responses=_CARD_READ_REFUSALS)
def card_read(project: str, ref: str) -> dict:
    """One card, without its board — the read a drawer, a page that names who asked for a card and
    a check before an action on it use. It answers what the board's drawer reads (the card's
    `ref`, `readable`, `state`, `title`, `body`, `opened_by_product` and controls), carries only
    the count of its comments (`comments_count`, never the thread inline) and works on a project
    that runs on tickets alone: the tracker is read whether or not the project has a board."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.tracker.registry import build_tracker

    proj, clean, token = _card_project_and_ref(project, ref)
    board = build_board(proj, token=token)
    tracker = build_tracker(proj, token=token)
    return _card_detail(tracker, clean, project=proj, board=board, with_comments=False)


@_read("/api/loops/{project}", read_models.LoopsRead)
def open_loops(project: str, request: Request) -> dict:
    """Everything the agents are still waiting on (ADR-0021) — the VISIBLE list.

    This surface is load-bearing, not decorative. The chase policy is deliberately bounded to one
    reminder, and the ledger's own docstring answers continued silence with "a person looking at
    the list" — a list which, until this endpoint, existed nowhere: after its single chase, an
    unacknowledged finding was alive in the store and visible to nothing. A review finding that
    can only be closed by a human `ack` NEEDS a place where that human can see it is still open.

    NOBODY ELSE'S PRIVATE ITEMS (#267 slice 3). A delivery owed to somebody in their own
    conversation with the product role carries that conversation on its loop, so it can be
    announced there; this list is the operator's, and an operator is another person. The one rule
    the product's agenda and chat use decides (`product/agenda.py`): the room's items — every
    agent's own among them — and the caller's own, never another person's."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import UNFILED, waiting
    from beeverforge.product import agenda, events

    actor = _actor(request)
    try:
        room = events.room_of(ProjectRegistry().get(project))
    except KeyError:
        room = project
    viewer = agenda.Viewer(own=actor.conversation, person=actor.id)
    # WHAT A BREAKDOWN LEFT OUT WAITS ON NOBODY (#564, review of #621): it is on the requirement's
    # row, and this list is of what somebody is waiting on
    loops = [x for x in waiting(agenda.visible(loop_store.read(project), viewer, room=room))
             if x.kind != UNFILED]
    return {
        "project": project,
        "waiting": [
            {
                "kind": x.kind, "subject": x.subject, "about": x.about, "owner": x.owner,
                "state": x.state, "opened": x.ts, "chased": x.chased_ts,
                "context": x.context,
            }
            for x in loops
        ],
    }


@contextlib.contextmanager
def _readable_store(what: str):
    """Turn an unreadable message store into a 503 that SAYS SO (#126).

    503, not 200-with-nothing and not 409. Every route this wraps is one half of a human gate: the
    inbox that shows a question, and the click that answers one. An outage used to render as a
    factory with nothing to say and — for a question the operator could still see on their screen —
    as "that question is not open; it was answered already", which blames a person for a decision
    nobody made. A status a client can retry, with a sentence naming the store, is the honest
    answer to "I could not look".
    """
    from beeverforge.observability.query import StoreUnreadable

    try:
        yield
    except StoreUnreadable as exc:
        log.error("the message store would not answer while trying to %s: %s", what, exc)
        raise HTTPException(
            status_code=503,
            detail=f"could not {what} — the message store did not answer. Nothing was lost and "
                   f"nothing was decided; try again in a moment.") from exc


@_read("/api/messages/{project}", read_models.MessagesRead)
def channel_messages(project: str) -> dict:
    """What the factory has said to this project, and what it is waiting to hear back (C-25).

    THE PANEL'S HALF OF THE CHANNEL AXIS. Everything this platform produces goes to
    `ChannelAdapter.say`, and until the panel became a provider there was exactly one adapter
    behind it — so a deployment with no Slack workspace got the messages written, delivered and
    dropped. Not a quieter factory: a silent one.

    Pull, deliberately. There is no socket here and no push; the browser asks, which is also why
    an operator who never opens the panel is not reached. That limitation is real and is why a
    deployment needing to reach somebody who is NOT looking still wants a push channel."""
    from beeverforge.memory import messages as channel

    with _readable_store("read this project's messages"):
        history = channel.read(project)
    return {
        "project": project,
        "messages": [
            {"kind": m.kind, "text": m.text, "ts": m.ts, "channel": m.channel,
             "token": m.token, "answer": m.answer, "by": m.by}
            # `told` rows travel with the rest: the operator's own turns are part of the thread,
            # and the panel needs them to render a conversation rather than a monologue (#123).
            for m in history
        ],
        "pending": [_waiting_question(project, q) for q in channel.pending(project)],
        # THE STAGED SUGGESTION, SERVED RATHER THAN REMEMBERED BY THE TAB (#123). It used to live
        # only in the browser array that produced it, so a refresh at the moment the platform was
        # waiting on a decision discarded that decision silently.
        #
        # WHETHER IT MAY STILL BE PRESSED IS DECIDED HERE, not in the browser. The rules —
        # superseded, answered, expired — are a fold over the same append-only rows, and a second
        # copy of them in JavaScript is the kind of second spelling this codebase keeps paying
        # for. `reason` is non-empty for one that must be shown and NOT offered: a suggestion that
        # quietly stops working teaches the same lesson as one that vanishes.
        "suggestion": _staged_suggestion(project, channel),
    }


@functools.lru_cache(maxsize=256)
def _row_named(token: str, payload: str) -> actions.AnswerRow:
    """`actions.row_for_answer`, read once for each stored proposal. The panel's socket reads the
    questions every `_STREAM_TICK`, and a proposal that cannot be read logs its warning each time it
    is tried. The answer's own route does not come through here: it reads what is stored then."""
    return actions.row_for_answer(token, payload)


def _waiting_question(project: str, question) -> dict:
    """One question that waits, as a page is served it.

    `action` AND `issue` ARE WHAT ITS ANSWER IS ADMITTED AS, read by the function the answer's own
    route reads (`actions.row_for_answer`). Whether this caller is admitted to it is `GET
    /api/v1/may`'s to say, asked with the question's `token` before a page offers the buttons. Whose
    proposal it is stays out: the admission reads it, and a person reading the floor is not told it
    here."""
    admitted = _row_named(question.token, question.payload)
    return {
        "token": question.token, "text": question.text, "ts": question.ts,
        "action": admitted.action, "issue": admitted.issue,
        "options": [{"key": "approve", "label": question.approve},
                    {"key": "reject", "label": question.reject}],
        "answer": {"method": "POST", "url": f"/api/messages/{project}/answer",
                   "body": {"token": question.token, "answer": "approve | reject"}},
    }


def _labels_for(action: str) -> dict[str, str]:
    """What each parameter of `action` is, or `{}` for a row this deployment does not have."""
    spec = actions.CATALOG.get(action)
    return spec.described if spec else {}


def _staged_suggestion(project: str, channel) -> dict | None:
    """What the tech-lead last proposed, and whether a person may still act on it.

    ITS OWN GUARD, not its caller's. This runs after `channel_messages` has already read the
    history, OUTSIDE that `with` — so a store that failed on this second read escaped as a 500
    while the first read was carefully turned into a 503. Found by the guard for this card rather
    than by looking, which is the point of deriving it from the app instead of listing routes."""
    with _readable_store("read what the tech-lead is proposing"):
        found = channel.staged(project)
    if found is None:
        return None
    message, reason = found
    proposal = channel.read_suggestion(message)
    if proposal is None:  # pragma: no cover — `staged` only returns rows that decode
        return None
    return {
        "token": message.token, "ts": message.ts,
        "action": proposal[0], "issue": proposal[1],
        # WHAT THE BUTTON WILL ACTUALLY DO (#170). Approving `adjust #87` without seeing the
        # instruction is approving a blank cheque — the panel renders these beside the verb.
        "params": proposal[2],
        # AND WHAT EACH ONE IS, from the catalogue row (#172). The page paints `labels[k] || k`;
        # resolving it here is what keeps the panel from growing its own opinion about what an
        # `instruction` is — and what lets a client's own front end render the same card without
        # re-implementing the vocabulary.
        "labels": _labels_for(proposal[0]),
        "live": not reason, "reason": reason,
        "act": {"method": "POST", "url": f"/api/messages/{project}/suggestion",
                "body": {"token": message.token}},
    }


class ChannelAnswerResult(BaseModel):
    """`POST /api/messages/{project}/answer` — the answer recorded, and who gave it. A staged
    proposal's resolution also carries the gate's `outcome` and its sentence; a plain question's
    answer leaves both out."""

    model_config = ConfigDict(extra="allow")

    project: str
    token: str
    answer: Literal["approve", "reject"]
    by: str
    outcome: str | None = None
    message: str | None = None


#: An answer to no open question: the route's 409 and what `GET /api/v1/may?question=` says of it.
_QUESTION_NOT_OPEN = ("that question is not open — it was answered already, or it belongs to "
                      "another project. Nothing was recorded.")


@app.post("/api/messages/{project}/answer", dependencies=_AUTH,
          response_model=ChannelAnswerResult, response_model_exclude_unset=True,
          responses=_detail_refusals(400))
def answer_channel_message(project: str, body: dict, request: Request) -> dict:
    """A person answering a question the factory asked on the panel.

    THE TOKEN IS THE SUBJECT, not the position in a list. It identifies what the reader was SHOWN,
    so an answer arriving after the staged proposal changed cannot be applied to its replacement —
    the difference between approving a proposal and approving something else in its name.

    Refuses an answer to a question that does not exist or is already answered, rather than
    recording it: a second click on a stale page must not read as a second decision.

    WHO ANSWERED IS RESOLVED, NEVER DECLARED (adversarial review of C-25/C-26). The first
    version read `by` from the request body: the panel sent none — so every answer's audit row
    named nobody — and any caller holding a panel credential could write somebody ELSE's name
    into the append-only record, the precise spoofing `_subject`'s named-person rule exists to
    prevent. The body's `by` is now ignored; identity comes from the credential, and so does the
    name an anonymous caller is recorded under: the one its credential is known by. A label it
    sends in X-BeeverForge-Actor is not who answered, and not who the product gate is asked
    about."""
    from beeverforge.memory import messages as channel

    token = str((body or {}).get("token") or "").strip()
    answer = str((body or {}).get("answer") or "").strip().lower()
    who = _subject(request)
    # TWO DIFFERENT QUESTIONS. `user` is WHO DECIDES — the id the product gate checks against its
    # allowlist and against the proposal's requester — and a credential that names nobody is
    # asked about as nobody. `by` is THE RECORD: the id, or for an anonymous caller the name the
    # provider gives its credential. Neither is ever something the request said about itself.
    user = who.id if who.known else ""
    by = user or who.display
    if not token:
        raise HTTPException(status_code=400, detail="which question — the token is missing")
    if answer not in ("approve", "reject"):
        raise HTTPException(
            status_code=400,
            detail=f"an answer is 'approve' or 'reject', not {answer!r} — a question with two "
                   f"buttons cannot be answered with a third thing")
    # THE READ COMES FIRST AND IT MAY FAIL OUT LOUD (#126). This `if` used to read an unreadable
    # store as an EMPTY pending list, so an outage answered a person's click with "it was answered
    # already" — the platform inventing a decision, in a sentence that blames them for it.
    actor = _actor(request)
    try:
        with _readable_store("check that question"):
            questions = channel.pending(project)
    except HTTPException as exc:
        actions.audit(actions.row_for_answer(token).action, by=actor, project=project,
                      outcome=actions.refused(actions.UNAVAILABLE, str(exc.detail)))
        raise
    open_now = [q.token for q in questions]
    # WHICH ROW'S DECISION THIS ANSWER TAKES (#1173): the staged product proposal's own row,
    # `notice_answer` for a notice to the operators, or `ask` for any other question that stages
    # nothing — read by the function that names it on the question (`_waiting_question`) and that
    # `GET /api/v1/may?question=` asks too, so what a page was told is what decides here. The policy
    # is asked before anything is recorded or run, and one audit line in `perform`'s format leaves
    # for either outcome.
    question = next((q for q in questions if q.token == token), None)
    admitted, got = actions.admit_answer(token, getattr(question, "payload", ""), by=actor,
                                         project=project)
    row = admitted.action
    if not got.allowed:
        out = actions.refused(got.code, got.why, reason=got.reason,
                              **({"role": got.role} if got.reason == actions.NOT_ROLE else {}))
        actions.audit(row, by=actor, project=project, outcome=out)
        return _catalog_refusal(out)
    try:
        if token not in open_now:
            raise HTTPException(status_code=409, detail=_QUESTION_NOT_OPEN)
        # A STAGED PRODUCT PROPOSAL RESOLVES THROUGH THE SAME GATE THE SLACK CLICK USES (C-33,
        # #70). Its token carries a `|fingerprint`; a plain question's does not. The staging is
        # DURABLE now — remember() mirrors every proposal into this store with a frozen payload,
        # and the gate's pending_for/consume read and record through it — so this resolution
        # works across processes: the first wiring of this branch read another process's memory
        # and was reverted for it.
        #
        # NO LONGER A REACH INTO THE VENDOR PACKAGE (#105). The EXECUTOR of a confirmation moved
        # to `beeverforge/product/confirm.py`, so this route calls the core gate directly and the
        # documented exception this file used to carry in `test_provider_seams` is deleted — the
        # panel and the Slack click now run the SAME function rather than the panel running
        # Slack's.
        # AUTHORIZATION: `may_act` reads `project.product.admins`, which holds the subject ids the
        # deployment's surfaces mint — panel ids for a panel deployment. Registry configuration,
        # not code.
        if "|" in token:
            from beeverforge.product import confirm as staged_gate

            proj = _project_or_404(project)
            code, sentence = staged_gate.answer_staged(
                proj, token=token, approved=(answer == "approve"), user=user, via="panel")
            if code == "unauthorized":
                raise HTTPException(status_code=403, detail=sentence)
            if code == "expired":
                # THE GATE THAT FOUND IT EXPIRED ANSWERED ITS ROW `expired`, BY NOBODY (#274).
                # Writing the click after it would put this person's approve or reject on a
                # proposal nothing performed — an audit trail saying who agreed to what must not
                # say that. Only when that best-effort record did not land is the row cleared
                # here, with the same word.
                from beeverforge.product.staging import EXPIRED

                with _readable_store("retire that question"):
                    if token in [q.token for q in channel.pending(project)]:
                        channel.answer(project, token=token, answer=EXPIRED)
                raise HTTPException(status_code=409, detail=sentence)
            if code in ("gone", "replaced"):
                channel.answer(project, token=token, answer=answer, by=by)  # clears pending
                raise HTTPException(status_code=409, detail=sentence)
            if code == "refused":
                # THE MODULE DECLINED THE WRITE (#187): its word's status, the way `/api/act`
                # answers it — never the 200 decision payload below for a write that did not
                # happen
                from beeverforge.actions.catalog import _REFUSAL_CODE

                status = _STATUS.get(_REFUSAL_CODE.get(getattr(sentence, "refusal", "")), 500)
                raise HTTPException(status_code=status, detail=str(sentence))
            if code == "failed":
                # THE WRITE RAISED (#187): the person's sentence is "something broke", and it is
                # a 500
                raise HTTPException(status_code=500, detail=sentence)
            # `consume` already recorded the durable answer row inside the gate — recording it
            # again here would double the append-only history for one decision
            actions.audit(row, by=actor, project=project, outcome=actions.done(""))
            return {"project": project, "token": token, "answer": answer, "by": by,
                    "outcome": code, "message": sentence}
        if not channel.answer(project, token=token, answer=answer, by=by):
            raise HTTPException(
                status_code=503,
                detail="the answer could not be recorded, so nothing was decided — try again")
        _tell_who_raised_the_notice(project, token=token, answer=answer, by=by)
        actions.audit(row, by=actor, project=project, outcome=actions.done(""))
        return {"project": project, "token": token, "answer": answer, "by": by}
    except HTTPException as exc:
        code = next((c for c, status in _STATUS.items() if status == exc.status_code),
                    actions.FAILED)
        actions.audit(row, by=actor, project=project,
                      outcome=actions.refused(code, str(exc.detail)))
        raise


def _tell_who_raised_the_notice(project: str, *, token: str, answer: str, by: str) -> None:
    """AN OPERATOR ANSWERED A ROLE'S NOTICE (the call of 2026-12-12, `ops/notice.py`): the person
    who met the defect is told in the conversation it came from. The answer is recorded already;
    a telling that cannot be made is said in the log, never a failed answer."""
    from beeverforge.ops import notice

    if not token.startswith(notice.TOKEN):
        return
    try:
        proj = _project_or_404(project)
    except HTTPException:
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNTOLD project=%s token=%s — the project is not "
                    "registered here; the answer is recorded", project, token)
        return
    notice.answered(proj, token=token, answer=answer, by=by)


class SuggestionResult(BaseModel):
    """`POST /api/messages/{project}/suggestion` — the staged action's outcome, and which
    proposal it was."""

    ok: Literal[True]
    message: str
    code: Literal[""]
    data: dict[str, object]
    token: str
    action: str | None
    issue: str | None


class SuggestionRefusal(BaseModel):
    """The staged action's refused outcome, with its sentence also in `detail`."""

    ok: Literal[False]
    message: str
    code: str
    data: dict[str, object]
    token: str
    action: str | None
    issue: str | None
    detail: str


@app.post(
    "/api/messages/{project}/suggestion",
    dependencies=_AUTH,
    response_model=SuggestionResult,
    # A refusal the route raises (no token; a proposal that is gone; an unreadable store) is
    # `{detail}`; one the staged action returns is its outcome. Both can share a status.
    responses={status: {"model": SuggestionRefusal | HTTPRefusal,
                        "description": "The suggestion or its action was refused."}
               for status in sorted(_ACTION_REFUSAL_STATUSES | {400})},
)
async def approve_suggestion(project: str, body: dict, request: Request) -> JSONResponse:
    """A person approving the one action the tech-lead proposed (#123).

    THE WHOLE GESTURE IN ONE PLACE. The panel used to press this by posting to `/api/act/<verb>`
    with a verb it had remembered in a JavaScript array — so the approval was a fresh, unattached
    action, the thread kept no record that a decision had been made, and a refresh in between lost
    the proposal entirely.

    IT EXECUTES THROUGH `actions.perform`, exactly like every other door. The scope and admin check
    are applied to the credential that pressed the button, not to the one that composed the
    suggestion — a credential that could not resume a job cannot approve a proposal to resume it,
    even one addressed to somebody else.

    THE TOKEN IS THE SUBJECT, the rule this file already states for the product gate: it names WHAT
    was proposed, about which ticket, and when. An approval that arrives after the tech-lead has
    proposed something else is refused rather than applied to the replacement, and a second click
    on a stale page is refused rather than read as a second decision.
    """
    token = str((body or {}).get("token") or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="which suggestion — the token is missing")

    # THE SEQUENCE LIVES IN THE ACTION LAYER (#156). It used to live here, and the day the chat
    # learned to accept a proposal in words there would have been two implementations of
    # `perform` → retire the button → put the outcome in the thread. This route is the mapping
    # onto it, like every other door.
    outcome = await actions.run_staged(project=project, by=_actor(request), token=token)
    if not outcome.ok and outcome.code in (actions.CONFLICT, actions.UNAVAILABLE):
        raise HTTPException(status_code=_STATUS[outcome.code], detail=outcome.message)
    payload: dict[str, object] = {"ok": outcome.ok, "message": outcome.message,
                                  "code": outcome.code, "data": dict(outcome.data),
                                  "token": outcome.data.get("token", token),
                                  "action": outcome.data.get("action"),
                                  "issue": outcome.data.get("issue")}
    if not outcome.ok:
        payload["detail"] = outcome.message
    return JSONResponse(payload, status_code=_STATUS.get(outcome.code, 200))


@_read("/api/coordinator/messages", read_models.CoordinatorMessagesRead, refusals={
    503: "the durable engine is not declared, or it did not answer"})
async def coordinator_messages(request: Request = None) -> object:
    """The tech-lead coordinators' recent narrated updates (pickup / merge / deploy) — the panel
    polls this and toasts what's new; the SAME feed a future Slack/PO bot reads (API-first)."""
    tv, addr, ns = _temporal_or_503()
    try:
        client = await tv.connect()
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail=f"durable engine unreachable: {str(exc)[:150]}") from exc
    actor = _request_actor(request)
    return _list_answer(actor, _kept(await tv.coordinator_messages(client), actor))


# ── the live stream ──────────────────────────────────────────────────────────────────────────────
#
# `channel_messages` says of itself: *"Pull, deliberately. There is no socket here and no push;
# the browser asks."* That was an honest limitation and it is the one a client feels first — the
# panel polled the AGENT CONVERSATION every fifteen seconds, so a reply typed by the tech-lead
# sat invisible for up to fifteen seconds while somebody watched the screen. A chat that lags
# like that does not read as slow, it reads as broken.
#
# SERVER-SIDE DIFFING, NOT AN EVENT BUS, and the choice is deliberate rather than lazy. The
# producers (the worker, the coordinator, the tech-lead) are OTHER PROCESSES that write to a
# store; a true bus between them and the panel is a queue, a broker and a delivery guarantee —
# a change to every producer for a benefit the reader alone can have. So one watcher per
# connection reads the same store the endpoints read, at a tick nobody can perceive, and pushes
# only what CHANGED. The browser stops asking; the latency stops being visible.
#
# THE FALLBACK IS THE POINT, NOT THE FEATURE. A socket dies for reasons no code here controls —
# a proxy that does not pass Upgrade, a laptop lid, an App Runner idle timeout. This platform's
# headline invariant is that nothing stalls in silence, and a chat that quietly stopped receiving
# would be the purest possible violation of it: the screen looks fine and the factory is talking
# to nobody. So the client falls back to polling AND SAYS SO, and the server sends a `bye` frame
# with a reason whenever it can.

#: How often the watcher re-reads the store. Two seconds: fast enough that a reply feels immediate
#: and slow enough that a dozen panels open on a laptop deployment cost nothing measurable. A tick
#: reads the registry and the chat store, which are small files, and each project's box health
#: from the stream's memo (#86): a box is read again (a git sync through the repository cache and
#: an image or harness check) at most once per `_BOX_MEMO_WINDOW_S`, or on the next tick after this
#: process proves, registers, edits or toggles that project. It is not a git call per project per
#: tick, which it was once box health joined the row: 152 git calls and 7 to 21 s on 19 projects.
_STREAM_TICK = 2.0


def _stream_snapshot(project: str) -> dict:
    """Everything the panel watches, as one comparable value. Never raises.

    A failure here must not kill the socket — it must be REPORTED as an unreadable section, for
    the reason every port in this codebase separates `None` from `[]`: a chat that renders empty
    because the store could not be read is a claim about the conversation, and the truth is a
    claim about us.
    """
    out: dict = {}
    try:
        token = _box_remembered.set(True)
        try:
            out["projects"] = list_projects()
        finally:
            _box_remembered.reset(token)
    except Exception as exc:  # noqa: BLE001 — a broken registry read must not end the stream
        log.warning("stream: could not read the projects (%s)", str(exc)[:160])
        out["projects"] = None
    if project:
        out["chat"] = _stream_chat(project)
    return out


def _stream_chat(project: str) -> object:
    """The project's messages as the panel watches them, `None` when they could not be read."""
    try:
        return channel_messages(project)
    except Exception as exc:  # noqa: BLE001
        log.warning("stream: could not read %s's messages (%s)", project, str(exc)[:160])
        return None


# ── ONE READ, MANY SUBSCRIBERS ──────────────────────────────────────────────────────────────────
#
# EVERY CONNECTED BROWSER USED TO RUN ITS OWN LOOP (#145). This endpoint's docstring claimed "one
# backend poll feeds every connected client" and the code did the opposite: `gen()` was defined
# inside the handler, so N open tabs meant N registry reads and N store reads every two seconds,
# for ever. That is invisible with one operator and untenable the moment a customer connects a
# dashboard of their own — which is the thing this API is being opened up for.
#
# So the shared work is done ONCE, here, and handed to whoever is listening. What stays per
# subscriber is only what differs per subscriber: which project they are watching, and what they
# have already been told.
#
# NOT AN EVENT BUS, and that is still deliberate. The producers (the worker, the coordinator, the
# tech-lead) are OTHER PROCESSES writing to a store; a true bus between them and the panel is a
# queue, a broker and a delivery guarantee. This is one watcher reading the same store the
# endpoints read — the change is that there is now one of it rather than one per tab.
class _Broadcast:
    """The panel's shared reader. Started on the first subscriber, stopped after the last."""

    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()
        self._task: asyncio.Task | None = None
        #: Per project, the last snapshot read — so two people watching the same project cost one
        #: read, and a third watching another costs one more, not one per tab.
        self._seen: dict[str, dict] = {}

    def subscribe(self) -> asyncio.Queue:
        # BOUNDED. A subscriber whose socket has stalled must not grow a queue until the process
        # dies; it loses frames instead, and the next full snapshot repairs it.
        q: asyncio.Queue = asyncio.Queue(maxsize=8)
        self._subs.add(q)
        loop = asyncio.get_running_loop()
        if (self._task is None or self._task.done()
                or self._task.get_loop() is not loop):
            self._task = asyncio.create_task(self._run())
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)
        if not self._subs and self._task is not None:
            self._task.cancel()
            self._task = None

    def wants(self, project: str) -> None:
        """Somebody started watching a project. Read it on the next tick."""
        self._seen.setdefault(project, {})

    async def _run(self) -> None:
        while self._subs:
            try:
                for project in list(self._seen):
                    snap = await asyncio.to_thread(_stream_snapshot, project)
                    if snap != self._seen.get(project):
                        self._seen[project] = snap
                        self._publish(project, snap)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — one bad tick must not end the fan-out for
                # everybody. Named rather than swallowed: a reader that dies silently here looks
                # exactly like a factory with nothing to report.
                log.warning("the panel broadcast tick failed (%s)", str(exc)[:200])
            await asyncio.sleep(_STREAM_TICK)

    def _publish(self, project: str, snap: dict) -> None:
        for q in list(self._subs):
            try:
                q.put_nowait((project, snap))
            except asyncio.QueueFull:
                # A stalled subscriber drops this frame. It is repaired by the next snapshot it
                # does read, which is why every frame carries the whole section rather than a
                # delta against something the client may have missed.
                log.debug("a panel subscriber is not keeping up; dropping a frame")


_broadcast = _Broadcast()


def _tell_subscriber(queue: asyncio.Queue, item: tuple) -> None:
    """Queue `item` for a subscriber that may have stalled: the oldest frame makes room. NEVER THE
    GOODBYE: the credential has ended, so it stays and nothing else is said."""
    if queue.full():
        oldest = queue.get_nowait()
        if oldest[0] is _CREDENTIAL_ENDED:
            while not queue.empty():
                queue.get_nowait()
            item = oldest
    queue.put_nowait(item)


#: what the one event stream says of a floor stream that ended on an error
_STREAM_BROKE = "the stream ended on an error"


@app.websocket("/api/stream")
async def stream(ws: WebSocket) -> None:
    """Push what changed, as it changes. `?token=` + optional `?project=`.

    AUTHENTICATED HERE, EXPLICITLY, AND THAT IS NOT BELT-AND-BRACES. `_panel_gate` is an
    `@app.middleware("http")`, and Starlette's own first line is `if scope["type"] != "http":
    await self.app(...)` — a WebSocket bypasses it entirely. Mounting this route without its own
    check would have put every project name, every job and every word the factory has said to a
    client behind a URL with no credential at all, on the same service whose HTTP half is
    correctly gated. Read in the source before writing this, not assumed.

    The client may re-subscribe at any time by sending `{"project": "<name>"}` — opening a
    project's cockpit changes what it wants without dropping the socket.
    """
    # THE GATE THE MIDDLEWARE CANNOT SEE IS ASKED, NOT WRITTEN AGAIN. This was the rule copied out
    # by hand, and a copy checks what its author remembered: first identity and not scope (#145);
    # then, measured on 2026-09-19, identity and scope of a DIFFERENT credential — `?token=`, else
    # the cookie, never the header — so the socket and `GET` gave seven different answers to
    # thirteen presentations. It also logged no `DENIED_SCOPE_READ`, remembered no credential when
    # the panel happened to be open, and let a provider's exception escape with whatever it quotes.
    # So the open is the watch's FIRST ask: the same function, path, credential and failure
    # handling as every ask after it. Refused BEFORE `accept()` — the server answers the upgrade
    # with a 403 and no socket ever exists — with the codes the watch closes on below.
    #
    # THE DOOR'S TWO REFUSALS SURVIVE THE MOVE, because the verdict renders `_admission` (which
    # the hand-written copy had just been rewritten to call): a store that cannot be read is the
    # gate's 503, which maps to `unavailable` and closes 1011 — never 1008, never "signed out" —
    # and a credential scoped away from the floor is its 403, closed 1008 and logged
    # `DENIED_SCOPE_READ`, which the copy never wrote.
    watch = _CredentialWatch(ws.url.path, _credential_of(ws), getattr(ws.url, "query", ""))
    refused = await watch.asked()
    if refused is not None:
        await ws.close(code=_close_code(refused["why"]), reason=refused["why"])
        return


    await ws.accept()
    project = (ws.query_params.get("project") or "").strip()
    last: dict = {}
    queue = _broadcast.subscribe()
    _broadcast.wants(project)

    async def _resubscribe() -> None:
        """Follow the client between projects without dropping the socket."""
        nonlocal project, last
        while True:
            raw = await ws.receive_text()
            try:
                asked = json.loads(raw)
            except ValueError:
                continue
            if isinstance(asked, dict) and "project" in asked:
                wanted = str(asked.get("project") or "").strip()
                if watch.projects is not None and wanted:
                    stop = await asyncio.to_thread(
                        _named_project_refusal, "/api/stream", watch.subject,
                        watch.projects, wanted)
                    if stop is not None:
                        _tell_subscriber(queue, (_FLOOR_FRAME,
                                                 {"kind": "refused",
                                                  "why": str(stop.body.get("detail", ""))}))
                        continue
                project = wanted
                last = {}  # everything is new to this subscriber
                watch.follow(project)
                _broadcast.wants(project)
                # what is already being read is published only when it changes, and this subscriber
                # has seen none of it: it is told how the project stands
                _tell_subscriber(queue, (_RECHECKED, None))

    # …AND IT IS ASKED AGAIN WHILE THE SOCKET IS OPEN (#208). The handshake above is this
    # socket's only gate, and a socket outlives a session by as long as the tab stays open: it
    # went on pushing the project list and a project's conversation after `/auth/logout`. Same
    # watch as the event streams — the one the handshake asked. IT SPEAKS THROUGH THE
    # SUBSCRIBER'S OWN QUEUE, so the loop below stays the one place this socket is written to
    # and ended from — a second task closing it would leave that loop waiting on a queue for ever.
    async def _until_the_credential_ends() -> None:
        while True:
            await asyncio.sleep(watch.seconds_left())
            before = watch.projects
            ended = await watch.ended() if watch.due() else None
            if ended is None:
                if watch.projects != before:
                    _tell_subscriber(queue, (_RECHECKED, None))
                continue
            _tell_subscriber(queue, (_CREDENTIAL_ENDED, ended))
            return

    reader = asyncio.create_task(_resubscribe())
    watcher = asyncio.create_task(_until_the_credential_ends())
    try:
        # THE FIRST FRAME IS A FULL SNAPSHOT, so a client that connects mid-conversation renders
        # immediately instead of waiting for the next thing to change. A stream that only carries
        # deltas makes an empty screen indistinguishable from a quiet factory.
        hello = {"kind": "hello", "tick": _STREAM_TICK}
        if watch.projects is not None:
            hello_out = {**hello, "confined_to": sorted(watch.projects)}
        else:
            hello_out = hello
        await ws.send_text(json.dumps(hello_out))
        event_feed.feed().publish("/api/stream", hello)
        first = _confined_snapshot(await asyncio.to_thread(_stream_snapshot, project),
                                   watch.projects, project)
        first_frame = {"kind": "update", "project": project, **first}
        await ws.send_text(json.dumps(first_frame))
        if watch.projects is None:
            # the one event stream is every unconfined reader's: a cut snapshot is not theirs
            event_feed.feed().publish_floor(first_frame)
        last = first
        while True:
            # THE DIFF IS STILL PER SUBSCRIBER, because two people watching the same project may
            # have connected at different moments and been told different things. Only the READ
            # is shared — which is the expensive half.
            for_project, snap = await queue.get()
            if for_project is _CREDENTIAL_ENDED:
                # The `bye` the page already reads, carrying the same typed answer the event
                # streams end with; 1008 (policy) for a refusal, 1011 when nobody could be asked.
                bye = {"kind": "bye", "reason": snap.get("detail", ""), "ended": snap}
                await ws.send_text(json.dumps(bye))
                event_feed.feed().publish("/api/stream", bye, project=project)
                await ws.close(code=_close_code(snap["why"]), reason=snap["why"])
                return
            if for_project is _FLOOR_FRAME:
                await ws.send_text(json.dumps(snap))
                # an answer to this socket's own request: kept for it alone, as the product
                # chat's refusals are
                event_feed.feed().publish("/api/stream", snap, only_reader=queue)
                continue
            if for_project is _RECHECKED:
                # the confinement or the project changed: what was last read is cut again and sent
                for_project, snap = project, _broadcast._seen.get(project)
                if not snap:
                    continue
            if for_project != project:
                continue
            snap = _confined_snapshot(snap, watch.projects, project)
            changed = {k: v for k, v in snap.items() if last.get(k) != v}
            if changed:
                changed_frame = {"kind": "update", "project": project, **changed}
                await ws.send_text(json.dumps(changed_frame))
                if watch.projects is None:
                    event_feed.feed().publish_floor(changed_frame)
                last = snap
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # noqa: BLE001 — say goodbye rather than vanish
        log.warning("the panel stream ended (%s)", str(exc)[:200])
        try:
            goodbye = {"kind": "bye", "reason": str(exc)[:200]}
            await ws.send_text(json.dumps(goodbye))
            # EVERY READER OF THE ONE STREAM GETS THIS COPY, so it names no exception: that is in
            # the log above, and the socket whose stream broke is told it
            event_feed.feed().publish("/api/stream", {**goodbye, "reason": _STREAM_BROKE},
                                      project=project)
        except Exception as bye_failed:  # noqa: BLE001 — the socket is likely already gone
            # SAID, NOT SWALLOWED — `test_no_silent_failures` caught this as a bare `pass` and it
            # was right to. "The socket is already gone" is the LIKELY cause and not a measured
            # one; a serialisation bug here would look identical and would mean every stream ends
            # without its goodbye, which is the client's only signal to fall back deliberately
            # rather than by timeout. DEBUG, because on an ordinary disconnect it is noise.
            log.debug("could not send the stream's goodbye frame (%s)", bye_failed)
    finally:
        reader.cancel()
        watcher.cancel()
        _broadcast.unsubscribe(queue)


@app.websocket("/api/product/stream")
async def product_stream(ws: WebSocket) -> None:
    """THE PRODUCT CHAT (#266 slice 5, ADR-0051 D15): the conversation with the product role, and
    the role's presence in it, pushed to the page as they happen — on every page of the panel.

    A SOCKET OF ITS OWN, NOT A SECTION OF `/api/stream`. That one is the floor's: the gate reads
    its path as a floor read (`_scope_of_path`), so a credential scoped to the product area — the
    person this chat is most for — is refused it at the handshake. Carrying the product chat there
    would mean opening the floor's socket to product credentials and filtering the floor out of it
    frame by frame; one filter forgotten is the jobs dashboard in a business analyst's browser.
    Under `/api/product/` the gate already answers who may open it, and the one filter this socket
    needs is the one it is about: which conversation's words reach which person
    (`product_chat.may_receive`).

    AUTHENTICATED AS EVERY OTHER DOOR IS, here and before `accept()`, because no HTTP middleware
    runs for a socket (see `stream`): the same watch, the same credential `_credential_of` reads —
    the cookie a browser sends by itself, so NO CREDENTIAL IS PUT IN THE SOCKET'S URL — asked again
    on the watch's clock while the socket is open. The person it speaks as is the one that
    credential names (`_subject_of`), never a name the page sends; the page only says which
    project, and whether it wants the room or its own conversation."""
    presented = _credential_of(ws)
    gate = _CredentialWatch(ws.url.path, presented, getattr(ws.url, "query", ""))
    said_no = await gate.asked()
    if said_no is not None:
        await ws.close(code=_close_code(said_no["why"]), reason=said_no["why"])
        return
    actor = _actor_of(ws, await asyncio.to_thread(_subject_of, presented))
    await ws.accept()
    from beeverforge.api import product_chat

    await product_chat.serve(ws, actor=actor, watch=gate, close_code=_close_code)


@_read("/api/metrics", read_models.MetricsRead)
def cost_metrics(project: str | None = None, request: Request = None) -> dict:
    """The PER-PROJECT cost dashboard payload — spend by period / model / harness / role + a
    per-task table, from the metrics table (observability.metrics), with the token counts and the
    share of the input the prompt cache served (`cache_by_*`). `project` scopes it (defaults
    to the first project). Best-effort: empty series when the table is unset/unreadable, so the
    Costs view renders 'no data yet' instead of erroring.

    AND THE PROJECT'S AUTONOMY (#85), under `autonomy`, its sentences in the project's language —
    a block of this route rather than a route of its own: what it measures is the operator's, like
    the spend beside it."""
    from beeverforge.api.metrics_view import cost_dashboard

    actor = _request_actor(request)
    confined = actor.projects if actor is not None else None
    chosen = project
    if confined is not None and chosen is None:
        chosen = sorted(confined)[0] if confined else ""
    answer = cost_dashboard(project=chosen, language_of=_project_language,
                            control_of=_project_control, only=confined)
    answer.update(_confined_field(actor))
    return answer


def _project_control(name: str) -> int | None:
    """One ticket in how many of `name` runs without the knowledge map (0: none, so what the map
    saves is not being measured), or `None` for a project this registry does not hold."""
    from beeverforge.knowledge.experiment import control_one_in

    try:
        return control_one_in(ProjectRegistry().get(name))
    except Exception:  # noqa: BLE001 — as `_project_language`: no answer is not a broken page
        log.info("no registered project %r to ask for its control", name, exc_info=True)
        return None


def _project_language(name: str) -> str | None:
    """The language `name` speaks first, or `None` (English) for a project this registry does not
    hold — the dashboard lists every project the store has rows for, de-registered ones among
    them, and a sentence in the default language is better than no dashboard."""
    try:
        return getattr(ProjectRegistry().get(name), "language", None)
    except Exception:  # noqa: BLE001 — an unknown or unreadable registry entry speaks the default
        log.info("no registered project %r to take a language from — the dashboard speaks the "
                 "default", name, exc_info=True)
        return None


#: How many tasks one page of `/api/v1/tasks/{project}` carries, the most a caller may ask for,
#: and the window it reads when none is named.
TASKS_PAGE = 50
TASKS_PAGE_MAX = 200
TASKS_WINDOW_DAYS = 30

_TASKS_REFUSALS = {
    400: {"model": read_models.Refusal, "description":
          "a filter was not a valid value: `since` or `until` not ISO-8601 or in the wrong order, "
          "an unknown `reason`, `min_repairs`, `min_cost` or `limit` out of range, or a cursor "
          "that is not one of this read's (one past the end is an empty page)"},
    404: {"model": read_models.Refusal, "description": "no project of that name in this deployment"},
    503: {"model": read_models.Refusal, "description":
          "the deployment's metrics store could not be read"},
}


def _task_rows(project: str) -> tuple[list[dict], bool]:
    """The project's rows and whether a store is kept at all; a store that would not answer is a
    503, never a project with no bad task."""
    from beeverforge.api.metrics_view import _configured_sink

    try:
        sink = _configured_sink(must_build=True)
        rows = [] if sink is None else sink.scan()
    except Exception as exc:  # noqa: BLE001 — whatever a sink raises, it was not read
        log.warning("the task list could not read the metrics store: %s", exc)
        raise HTTPException(status_code=503, detail=(
            "could not read the metrics store, so which tasks went badly is unknown. Try again "
            "in a moment.")) from exc
    return [r for r in rows if str(r.get("pk") or r.get("project") or "") == project], \
        sink is not None


def _task_journals(project) -> dict[str, list[dict]]:
    """Every journal this machine holds for the project, by card ref. One that cannot be read is
    left out, which reads as not recorded."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.paths import project_log_dir

    found: dict[str, list[dict]] = {}
    for path in sorted(project_log_dir(project).glob("*-events.jsonl")):
        try:
            events = _read_events(path)
        except (OSError, ValueError) as exc:
            log.warning("a journal could not be read for the task list: %s", exc)
            continue
        ref = canonical_ref(events[0].get("ticket_id")) if events else ""
        if ref:
            found[ref] = events
    return found


@app.get("/api/v1/tasks/{project}", **_reads(read_models.TasksRead), responses=_TASKS_REFUSALS)
def problem_tasks(project: str, since: str = "", until: str = "", reason: str = "",
                  min_repairs: int = 1, min_cost: float | None = None, cursor: str = "",
                  limit: int = TASKS_PAGE) -> dict:
    """The project's tasks that went badly in a time window, newest first: those with a repair
    pass, a park, resumption or adjustment, or a review that judged nothing, each with why.

    `since` and `until` are inclusive ISO-8601 bounds (the last 30 days when not named).
    `reason` keeps one of `repair`, `intervention`, `inconclusive_review` or `cost`;
    `min_repairs=2` keeps repeated repair; cost puts a task on the list only against `min_cost`,
    in US dollars. `limit` is 1 to 200 (default 50) and `cursor` the `next_cursor` of the page
    before. A number nothing recorded is `null`, never zero, and `not_recorded` counts the tasks
    of the window it is so for. A floor read, like `/api/metrics`."""
    from datetime import UTC, datetime, timedelta

    from beeverforge.observability import task_problems
    from beeverforge.observability.query import _moment

    proj = _project_or_404(project)
    end = _moment(until) if until else datetime.now(UTC)
    start = (_moment(since) if since
             else end - timedelta(days=TASKS_WINDOW_DAYS) if end else None)
    problem = ""
    if start is None or end is None:
        problem = "since and until must be ISO-8601 times"
    elif start > end:
        problem = "since must not be after until"
    elif reason and reason not in task_problems.REASONS:
        problem = f"reason must be one of {', '.join(task_problems.REASONS)}"
    elif min_repairs < 1:
        problem = f"min_repairs must be 1 or more, got {min_repairs}"
    elif min_cost is not None and not min_cost > 0:
        problem = "min_cost must be more than 0"
    elif reason == "cost" and min_cost is None:
        problem = "reason=cost needs min_cost, the cost a task is listed from"
    elif limit < 1 or limit > TASKS_PAGE_MAX:
        problem = f"limit must be between 1 and {TASKS_PAGE_MAX}, got {limit}"
    elif cursor and not (cursor.isascii() and cursor.isdigit() and len(cursor) < 10):
        problem = f"that cursor is not one this read gave: {cursor!r}"
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    rows, kept = _task_rows(project)
    language = _project_language(project)
    answer = task_problems.task_list(
        rows, _task_journals(proj), project=project, since=start, until=end,
        language=language, reason=reason, min_repairs=min_repairs, min_cost=min_cost,
        offset=int(cursor or 0), limit=limit)
    if not kept:
        from beeverforge.techlead import voice

        answer["said"]["store"] = voice.say(voice.TASKS, "no_store", language)
    return {**answer, "store": "read" if kept else "none"}


@app.get("/api/v1/tasks/{project}/{ref}", **_reads(read_models.TaskRead),
         responses={**_TASKS_REFUSALS,
                    400: {"model": read_models.Refusal, "description": "not a card's reference"},
                    404: {"model": read_models.Refusal, "description":
                          "no project of that name, or nothing recorded about that card"}})
def problem_task(project: str, ref: str) -> dict:
    """One task's records: why it is on the list, its attempts, parks, reviews with the criteria
    each recorded, gate results and pull request. `ref` is the card's, as `/api/v1/cards/` and
    the job journal read take it. The reviews and gates come from the job journal (`journal`:
    `read`, `absent` or `unreadable`). Nothing here is read from the current configuration."""
    from beeverforge.actions import _clean_ref
    from beeverforge.observability import task_problems

    _project_or_404(project)
    clean, problem = _clean_ref(ref)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    rows, kept = _task_rows(project)
    journal, unreadable = [], False
    try:
        journal = _events(project, clean)
    except (JournalUnreadable, OSError, ValueError) as exc:
        log.warning("the journal of %s#%s could not be read: %s", project, clean, exc)
        unreadable = True
    found = task_problems.task_detail(rows, clean, journal, journal_unreadable=unreadable,
                                      language=_project_language(project))
    if found is None:
        raise HTTPException(status_code=404, detail=f"nothing is recorded about card {clean}")
    return {"project": project, "store": "read" if kept else "none", **found}


@app.get("/api/jobs/{project}/{issue}/events")
def job_events(project: str, issue: str) -> list[dict]:
    """One run's log. A project this deployment does not have is a 404 — `registry.get` raises
    KeyError, which reached the client as a 500 and read as "the panel is broken" for what is
    only a stale bookmark or a de-registered project.

    A remote box that could not be read is a 503 carrying the sentence (#298) — a status the page
    reads as "couldn't read this run's log", never a 200 with an empty journal."""
    _project_or_404(project)
    try:
        return _events(project, issue)
    except JournalUnreadable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/jobs/{project}/{issue}/stream")
async def job_stream(project: str, issue: str, request: Request) -> StreamingResponse:
    # a de-registered project is a 404, not a 500 — see `job_events`
    path = events_file(_project_or_404(project), issue)
    # Resume from where a reconnecting client left off (Last-Event-ID), by EVENT COUNT
    # with a versioned id (`v2-<n>`) — an old/foreign id is ignored rather than
    # misinterpreted, so a reconnect can never skip or duplicate the feed (M12/R5).
    last_id = request.headers.get("last-event-id") or ""
    start = int(last_id[3:]) if last_id.startswith("v2-") and last_id[3:].isdigit() else 0

    async def gen():
        emitted = start
        seen: list[str] = []  # one canonical, append-only event sequence for this stream
        # the remote box's incremental tail (built only if needed — R6; once per stream, with a
        # bounded retry — `_StreamTail`)
        stream_tail = _StreamTail(project, issue)
        remote: bool | None = None  # asked once per stream: the answer is the deployment's
        for tick in range(86400):  # up to ~24h; a client disconnect ends the generator
            if path.exists():  # local journal — cheap live tail (co-located worker)
                seen = [ln for ln in path.read_text().splitlines() if ln.strip()]
            else:
                # GUARDED, like `_events` — C-11c fixed that reader and left this one, with
                # nothing asserting the two agree. On a local install the journal is absent (the
                # panel reads a volume the journal is not written to, #67), so this branch was not
                # a fallback: it was the ONLY path the stream ever took, at ~28,800 remote reads
                # per open card per day against a log group the operator does not have.
                if remote is None:
                    remote = _boxes_are_remote()  # once: an unknown kind warns, not per tick
                tail = (await asyncio.to_thread(stream_tail.get, tick)) if remote else None
                if tail is not None:
                    try:
                        seen += [json.dumps(e) for e in await asyncio.to_thread(tail.fetch_new)]
                    except Exception:
                        logging.getLogger("beeverforge.panel").warning("remote tail failed",
                                                                exc_info=True)
            if len(seen) > emitted:
                for line in seen[emitted:]:
                    yield f"data: {line}\n\n"
                    event_feed.feed().publish_log(project, issue, line)
                emitted = len(seen)
                yield f"id: v2-{emitted}\n\n"  # a reconnect resumes from this count
            else:
                yield ": hb\n\n"  # heartbeat — keep the idle SSE alive (App Runner drops it)
            await asyncio.sleep(1 if path.exists() else 3)

    return _event_stream(request, gen())


class NewJob(BaseModel):
    project: str
    issue: str
    sandbox: str = "worktree"
    promote: bool = False  # request the staging→prod path after the PR (C3)


@app.post("/api/jobs", dependencies=_AUTH)
async def trigger_job(body: NewJob, request: Request) -> dict:
    """Launch a local (subprocess) job. A mapping onto the `start` action (C-23) — the ref
    validation that used to live in `_valid_issue` now happens once, inside `perform`, for every
    transport rather than for this route alone."""
    outcome = await actions.perform("start", by=_actor(request), project=body.project,
                                    issue=body.issue, sandbox=body.sandbox, promote=body.promote,
                                    durable=False)
    _raise_unless_ok(outcome)
    return {"ok": True, "project": body.project, "issue": outcome.data.get("issue", body.issue)}


@_read("/api/promote/{project}/{issue}", read_models.PromoteRead, refusals={
    404: "no project of that name in this deployment"})
def promote_info(project: str, issue: str) -> dict:
    """Info for the prod-approval dialog: current version + suggested bumps + approvers.

    Read-only, and deliberately NOT an action (C-23): it does nothing, it only fetches what a
    form needs to populate itself with. `_its_forge_and_manifest` and `_env_prod_approvers` are
    imported from the action layer's catalog rather than duplicated here — they are the same
    lookups `approve_prod` and `promote` use to decide who may release, and a second copy is
    exactly the drift moving those two actions was meant to end."""
    from beeverforge.actions.catalog import (
        _env_prod_approvers,
        _its_forge_and_manifest,
        _step_up_window,
    )
    from beeverforge.semver import suggest

    # ASKED FIRST, AND BY THE ONE HELPER (#204): this `try` catches the deployed panel's missing
    # checkout and nothing else, so the registry's `KeyError` for a project somebody removed while
    # a card waited for its approval went out as a bare 500 — which the dialog reads as "the
    # panel's own API answered 500" about a release a person is trying to approve.
    p = _project_or_404(project)
    try:
        _, manifest, forge = _its_forge_and_manifest(project, issue)
        approvers, tag_prefix = manifest.prod_approvers, manifest.prod_tag_prefix
    except FileNotFoundError:
        # deployed panel: the registry's repo_path is a placeholder, no checkout exists —
        # the forge needs only the registry + token, and the approvers come from the same
        # sources the approve route accepts (env allowlist, else the password store)
        from beeverforge.adapters.forge.registry import build_forge
        from beeverforge.approvals import list_approvers
        from beeverforge.credentials import deployment_forge_token, forge_token_for

        # THE FORGE AXIS ASKS ITS OWN CREDENTIAL. `github_app.token_from_env()` stood here —
        # one vendor's mint handed to `build_forge` for ANY forge kind, and it overrode a
        # project's own `token_env` because an explicit `token=` wins over what a row resolves.
        # THE CARD'S OWN REPOSITORY (#1288): the version suggested is the next one of what is released
        from beeverforge.runtime.card_repo import _runner_view

        forge = build_forge(_runner_view(p, issue)[0],
                            token=forge_token_for(p) or deployment_forge_token(p))
        approvers, tag_prefix = _env_prod_approvers() or list_approvers(), "v"
    latest = forge.latest_tag()
    window = _step_up_window()
    return {
        "latest_tag": latest,
        "suggestions": suggest(latest),
        "approvers": approvers,
        "tag_prefix": tag_prefix,
        "step_up_seconds": window if isinstance(window, int) else None,
        "step_up_problem": window if isinstance(window, str) else "",
    }


class PromoteBody(BaseModel):
    version: str
    comment: str = ""
    #: The signed-in person's own password again, when this deployment asks for a step-up and its
    #: provider is the local one. Never the approver store's.
    proof: str = ""
    #: DEPRECATED break-glass for old clients: a name and a password from the approver
    #: store, honoured for a caller who is not signed in as a named person, and for one who
    #: is, under their own id, once their own step-up did not pass.
    approver: str = ""
    password: str = ""


@app.post("/api/promote/{project}/{issue}", dependencies=_AUTH)
async def promote_prod(project: str, issue: str, body: PromoteBody, request: Request) -> dict:
    """Authenticated human action to release to prod (ADR-0001 D-12). A mapping onto the
    `promote` action (C-23)."""
    outcome = await actions.perform("promote", by=_actor(request), project=project, issue=issue,
                                    version=body.version, approver=body.approver,
                                    password=body.password, proof=body.proof,
                                    comment=body.comment)
    if refusal := _refused_approval(outcome):
        return refusal
    return {"ok": True, "state": outcome.data.get("state"), "note": outcome.data.get("note")}


def _temporal():
    """(temporal_view module, address, namespace) — or RuntimeError if the runtime
    extra isn't installed. Kept lazy so the panel serves without temporalio."""
    try:
        from beeverforge.runtime.temporal import view as tv
    except ImportError as exc:  # runtime extra absent
        # The one sentence every surface gives for this condition (#178), not a second spelling —
        # and only when the library IS what is missing.
        from beeverforge.runtime.host import why_the_engine_cannot_be_read

        raise RuntimeError(why_the_engine_cannot_be_read(exc)) from exc
    addr, ns = tv.temporal_config()
    return tv, addr, ns


def _engine_ui(tv) -> dict:
    """The engine UI's address for a frame, and the sentence that stands in for it (#183).

    `ui_hint` IS ON EVERY FRAME, empty where the address is known, so the page never inherits a
    "nobody said" from a frame that predates somebody saying. Where the base is `""` every job's
    `temporal_url` is `""` too, and the page draws the engine link greyed with this as its title
    rather than as a link to wherever an empty `href` happens to resolve."""
    base = tv.ui_base()
    return {"ui_base": base, "ui_hint": "" if base else _engine_ui_unsaid()}


def _engine_ui_unsaid() -> str:
    """The sentence that stands in for an engine link nobody can draw — the definition's own."""
    from beeverforge.listeners import ENGINE_UI

    return ENGINE_UI.unsaid()


def _temporal_or_503():
    """`_temporal()` for the routes that answer 503 rather than degrading in the body.

    THE UNDECLARED ENGINE ARRIVES HERE NOW (#163). `temporal_config()` used to answer
    `localhost:7233` when nobody had said anything, so this could not fail — and a panel on a
    deployment that never configured Temporal reported "durable engine unreachable", which sent
    whoever read it looking at the network. The reason is a different sentence and it is the one
    that names the fix, so it is carried through rather than flattened into the connect failure
    below it.
    """
    try:
        return _temporal()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)[:300]) from exc


@_read("/api/temporal/jobs", read_models.EngineJobsRead)
async def temporal_jobs(request: Request = None) -> dict:
    """Live job state from the durable engine. Degrades gracefully: if the runtime
    extra is missing or the engine is down, the panel still renders (connected=False).

    `jobs` IS A LIST ONLY WHEN THE ENGINE ANSWERED ONE, and `None` when nobody could ask (#298).
    Every degraded branch sent `"jobs": []` beside `connected: False` and the error, and the page
    read that `[]` as the engine's answer: a running job left the screen for the few seconds one
    slow read arms `view._within`'s window, and "Scan TO-DO now" was offered over a floor a job
    was holding. The frame said "nothing is running" about a question it never got to ask. `[]`
    still means the engine answered and nothing is there.

    A LIST THAT WAS READ IS NOT THROWN AWAY with the read that failed after it. The job list is
    asked before the schedule read, so a schedule that does not answer leaves a job list that
    did; the frame is still `connected: False` (#146 pins that), and it carries what it read."""
    # WHICH CODE EACH HALF OF THIS DEPLOYMENT RUNS (#135), on the payload the page already streams.
    # A stack rebuilt by halves is a DEPLOYMENT fact, not a project's, so it belongs here and not in
    # the cockpit: it reaches every screen, it needs nobody to remember to fetch it, and it clears
    # ITSELF the moment the two halves match — no reload. That last part is the point. The operator
    # who is reading a stale panel is exactly the person who cannot tell whether a reload gave him
    # anything (pilot, 2026-08-17: rebuilt the worker, pressed F5, read a 28-hour-old page).
    #
    # Computed BEFORE the engine calls, and returned on every branch: a panel that cannot reach the
    # engine is if anything MORE likely to be the stale half, and that is the reading where the
    # operator most needs to be told which code is answering him.
    build = _build_report()
    actor = _request_actor(request)
    try:
        tv, addr, ns = _temporal()
    except RuntimeError as exc:
        return {"connected": False, "error": str(exc), "jobs": None, "build": build,
                **_confined_field(actor)}
    jobs: list[dict] | None = None
    try:
        client = await tv.connect()
        jobs = _kept(await tv.list_jobs(client, ns, **_engines_cut(actor)), actor)
        await _stamp_the_acceptances(jobs)
        intake = await _floor_reading.intake_cached(client)
        intake = _confined_intake(intake, actor.projects if actor is not None else None)
        return {
            "connected": True, "address": addr, **_engine_ui(tv), "build": build,
            "jobs": jobs, **_confined_field(actor),
            # WHETHER WORK IS PICKED UP AT ALL — a different fact from `connected`, which only
            # says the engine answers. See `tv.intake`: a paused poller under a live engine
            # rendered as a healthy factory, beneath a line promising that TO-DO cards start on
            # their own. Carried on the SAME payload the header already reads, so nothing has to
            # remember to fetch it.
            #
            # THROUGH THE SHARED MEMO, not `tv.intake` directly (#146, second pass). `loadEngine`
            # calls this on a 20-second interval AND ~600-800 ms after most manual actions, and one
            # `intake` is 1 + N + P sequential describes — 11 for five projects with products
            # (measured 2026-09-16). Each of the three readers used to pay that separately: driving
            # all three inside one window counted 3 reads at `tv.intake` before this and 1 after
            # (measured 2026-09-17). `intake_cached` RAISES like `tv.intake` did, so a failed read
            # still reaches the `except` below as a `connected: False` frame rather than arriving
            # as `"intake": None` beside `connected: True`.
            "intake": intake,
        }
    except Exception as exc:  # engine unreachable — never break the panel, but don't hide it
        logging.getLogger("beeverforge.panel").warning("temporal_jobs failed: %r", exc)
        return {"connected": False, "address": addr, "error": str(exc)[:200],
                "jobs": _kept_none(jobs, actor), "build": build, **_confined_field(actor)}


@_read("/api/jobs/{project}/{issue}/detail", read_models.JobDetailRead)
async def job_detail(project: str, issue: str) -> dict:
    """The card-click briefing: runtime, cost, PR, WHY the job is in its state, the review
    verdict + findings, the added suppressions (with location), the platform gates, and the
    GitHub CI checks — so an operator understands a `pr_open` at a glance (observability, not a
    bare status). Degrades gracefully."""
    try:
        tv, _addr, ns = _temporal()
    except RuntimeError as exc:
        return {"connected": False, "error": str(exc)}
    try:
        client = await tv.connect()
        return {"connected": True, **await tv.job_detail(client, project, issue, ns)}
    except Exception as exc:
        logging.getLogger("beeverforge.panel").warning("job_detail failed: %r", exc)
        return {"connected": False, "error": str(exc)[:200]}


#: How often the SSE stream re-reads the SLOW facts (the schedules, the build stamps) rather than
#: the job list. The stream ticks every 2s; these describe 1+N+P Temporal schedules (2 for one
#: project, 11 for five with products — measured 2026-09-16) and read a file, so they ride a
#: longer clock. Ten seconds is far inside the poller's own 3-minute tick.
#:
#: ONE NUMBER, TWO CALLERS (GitHub issue #146). `/api/floor` now throttles the same schedule read
#: on the same window, and the number lives in the neutral module rather than in this front end
#: (C-23) — the panel's comment claimed the route cached "server-side (`_STREAM_SLOW_S`)" while
#: the route cached nothing, and two constants is how that claim drifted without an edit.
_STREAM_SLOW_S = _INTAKE_TTL_S


class _EngineFrames:
    """The durable jobs' frame, read after read, as `/api/temporal/stream` sends it: the engine's
    client and the slow facts are kept between two reads."""

    def __init__(self) -> None:
        self.tv, self.addr, self.ns = None, "", ""
        self.client = None
        self.slow: dict = {}  # the cached intake/build pair
        self.slow_at = 0.0  # loop clock; 0.0 = never read

    def configure(self) -> None:
        """RAISES `RuntimeError` when this install cannot ask the engine (`_temporal`)."""
        self.tv, self.addr, self.ns = _temporal()

    async def next(self, projects=None) -> dict:
        if self.tv is None:
            try:
                self.configure()
            except RuntimeError as exc:
                return {"connected": False, "error": str(exc), "jobs": None}
        tv, addr, ns = self.tv, self.addr, self.ns
        try:
            if self.client is None:
                self.client = await tv.connect()
            now = asyncio.get_event_loop().time()
            if not self.slow or now - self.slow_at >= _STREAM_SLOW_S:
                # `intake` answers `known: False` on its own when a schedule cannot be read,
                # so a failed read reaches the page as "I could not check" rather than as a
                # stale answer wearing a fresh timestamp.
                #
                # THE INTAKE READ IS THE SHARED MEMO'S NOW (#146, second pass); `_build_report`
                # keeps this per-connection window. Two levels, on purpose: the local one bounds
                # the file read and drops everything on a blip (`self.slow, self.slow_at`, which a
                # process-wide memo has nothing to hang on), and the shared one stops N
                # connected browsers each paying 1 + N + P describes on their own clocks.
                #
                # AND THE BLIP CLEARS BOTH, which is what keeps #139's claim true now that the
                # read is shared: see the `except` branch below. Clearing only the local pair
                # would force a re-read the process-wide memo could answer with a value from
                # before the failure — the guard would still have read its line and the page
                # would still have been shown a poller state from before the engine died.
                self.slow = {"intake": await _floor_reading.intake_cached(self.client),
                             "build": _build_report()}
                self.slow_at = now
            frame = {"connected": True, "address": addr, **_engine_ui(tv),
                     "jobs": await tv.list_jobs(
                         self.client, ns,
                         **({} if projects is None else {"projects": frozenset(projects)})),
                     **self.slow}
        except Exception as exc:  # engine blip — emit a disconnected frame, retry
            logging.getLogger("beeverforge.panel").warning("temporal_stream: %r", exc)
            # THIS IS NO LONGER A RECONNECT, and it reads like one — so it says so here
            # (GitHub issue #134). `tv.connect()` hands back the client this process already
            # holds for the engine, so the next pass through the loop gets the SAME object;
            # nothing here can evict it, and nothing tries. That is intended: an engine blip
            # already reaches every caller as a degraded read, and dropping the pooled client
            # on each one would reopen the per-request leak on exactly the path that is already
            # unhappy. What dropping the LOCAL name still does is force the `if client is None`
            # branch on the next pass, so the stream asks `tv.connect()` for the engine's
            # client again instead of carrying this generator's own stale binding forward —
            # which is what picks up a client the pool has since replaced (a re-keyed target:
            # a moved address, a rotated API key, a cert rewritten in place).
            self.client = None
            # NEVER CARRY AN INTAKE READ FROM BEFORE THE BLIP (#139) — BOTH COPIES OF IT.
            # Dropping the local pair stopped being enough the moment the schedule read became
            # process-wide (#146, second pass): it forces a re-read, and the shared memo could
            # answer that re-read with the very value this line exists to discard. So the blip
            # clears the memo too, and the claim holds for every surface rather than for this
            # generator's own dict. Costs one fresh 1 + N + P read after a blip, on the
            # exceptional path; during a real outage there is nothing cached to drop, because
            # a read that raised is never stored.
            #
            # AND BOTH MEMOS, since the job list became process-wide too (#754): for
            # `tv.LIST_TTL_S` it hands every reader the list one of them scanned, and another
            # browser's stream or the floor may have scanned it just before the engine failed.
            # Without this line the pass after a blip, asked inside that window, was handed
            # the list from before it (measured 2026-10-19 with no sleep between passes, the
            # blip job-list case in `tests/test_a_frame_does_not_erase_what_it_omits.py`: 1
            # scan across the blip, the third frame's rows built by the first).
            self.slow, self.slow_at = {}, 0.0
            _floor_reading.forget_intake()
            tv.forget_jobs()
            frame = {"connected": False, "address": addr, "error": str(exc)[:200],
                     "jobs": None, "build": _build_report()}
        return frame


@app.get("/api/temporal/stream")
async def temporal_stream(request: Request) -> StreamingResponse:
    """Push the durable engine's job state to the panel AS IT CHANGES (SSE) — the floor
    updates in real time, no client polling, no refresh. One backend poll feeds every
    connected client; a frame is sent only when the state actually changes (plus the
    first frame on connect). Degrades to a single 'disconnected' frame if the engine or
    runtime extra is absent — the panel still renders.

    IT CARRIES WHAT THE HEADER READS, and until #139 it did not. This frame held `jobs` alone,
    while the page REPLACED its whole engine object with it — so `intake` (is the poller
    running?) and `build` (are the two halves the same code?) were wiped by every frame and
    restored only by the 20-second safety-net poll. Measured on the pilot: for the first 20
    seconds after every reload the header said `floor: running` whatever the poller was doing,
    and the build-split banner could not appear at all. That is the contradiction the operator
    reported — a screen stating a fact it had, at that instant, no way to know.

    THE SCHEDULE READS ARE CACHED, deliberately. `tv.intake` describes `1 + N + P` Temporal
    schedules — the poller, one per project whose rounds are on, one more per one declaring a `product`:
    2 for one project, 4 for three, 7 for three with products, 11 for five with products (measured
    2026-09-16, counting `get_schedule_handle(...).describe()`). Doing that every 2 seconds for
    every connected browser turns a status line into load. Ten seconds is far inside the poller's
    own 3-minute tick, so nothing observable lags.

    "3-5 schedules" stood here until 2026-09-17, four lines under the constant #146 rewrote, and
    was never a measurement — an unchecked number in a comment is the defect #146 is about, so it
    is corrected in the file that argument edits rather than left for the next reader to re-earn.

    A DISCONNECTED FRAME CARRIES `"jobs": None`, NEVER `[]` (#298) — the route's rule, on the frame
    that repeated the filler on every tick. A pass that raises has read no job list: the schedule
    read comes first, and the job list is the frame's last read."""

    watch = _CredentialWatch(request.url.path, _credential_of(request), request.url.query)
    state = getattr(request, "state", None)
    watch.projects = getattr(state, "confined_to", None)
    watch.subject = getattr(state, "subject", None)

    async def gen():
        try:
            engine = _EngineFrames()
            engine.configure()
        except RuntimeError as exc:
            frame = _confined_temporal({"connected": False, "error": str(exc), "jobs": None},
                                       watch.projects)
            yield f"data: {json.dumps(frame)}\n\n"
            return
        last = None
        while not await request.is_disconnected():
            frame = await engine.next(watch.projects)
            frame = _confined_temporal(frame, watch.projects)
            payload = json.dumps(frame, sort_keys=True)
            if payload != last:
                yield f"data: {payload}\n\n"
                if watch.projects is None:
                    event_feed.feed().publish_temporal(frame)
                last = payload
            else:
                # HEARTBEAT: with no state change nothing would traverse the wire, and App
                # Runner (and any proxy) silently drops an idle SSE connection — the browser
                # tab then freezes on the last frame it got, showing a finished job as still
                # 'in production' (the exact stale-panel bug). A comment line every tick keeps
                # the stream alive; EventSource ignores it but the socket stays open.
                yield ": hb\n\n"
            await asyncio.sleep(2)

    return _event_stream(request, gen(), watch, cut=True)


#: The one typed stream every told event of this process arrives on (#529). Born under `/api/v1/`,
#: like every other new read, with no unversioned alias; the four streams above stay until a
#: deprecation is decided.
EVENTS_STREAM_PATH = "/api/v1/events"
EVENT_STREAM_TICK = 2.0


def _event_about_card(envelope: dict, project: str, ref: str) -> bool:
    """Whether `envelope` names the card `ref` of `project` — its run's `ticket_id`, issue or ref."""
    from beeverforge.contracts.refs import canonical_ref

    if envelope.get("project") != project:
        return False
    data = envelope.get("data") or {}
    return any(isinstance(data.get(key), str) and canonical_ref(data[key]) == ref
               for key in ("ticket_id", "issue", "ref"))


@app.get(EVENTS_STREAM_PATH)
async def events_stream(request: Request, product: str = "", card: str = "",
                        cursor: str = "") -> StreamingResponse:
    """What the four streams push, on one typed, resumable stream.

    Each frame is the envelope of `docs/reference/events.schema.json` (`kind`, `id`, `at`,
    `project`, `product`, `data`), sent as an unnamed server-sent event with `id: <n>`; a client
    that reconnects with `Last-Event-ID: <n>` (or `?cursor=<n>`) gets every event after it, in
    order, none lost and none repeated. Without an id it starts at the next event. `?product=<key>`
    narrows to one product's events, its projects' floor, jobs and logs among them, and
    `?card=<project>/<ref>` to one card's run. No other stream has to be open. The existing four
    streams keep working."""
    from beeverforge.actions import _clean_ref
    from beeverforge.product.conversation import is_private, owner_of

    last_id = (request.headers.get("last-event-id") or cursor or "").strip()
    start: int | None = None
    if last_id:
        if not last_id.isdigit():
            raise HTTPException(status_code=400,
                                detail=f"that event id is not one this stream gave: "
                                       f"{last_id[:80]!r}")
        start = int(last_id)
    card_project = card_ref = ""
    if card:
        card_project, sep, card_ref = card.partition("/")
        if not sep or not card_project or not card_ref:
            raise HTTPException(status_code=400,
                                detail="card must name a project and a card as <project>/<ref>")
        clean, problem = _clean_ref(card_ref)
        if problem:
            raise HTTPException(status_code=400, detail=problem)
        card_ref = clean
    actor = await asyncio.to_thread(_actor, request)
    can_product = actor.scopes is None or actions.PRODUCT in actor.scopes
    watch = _CredentialWatch(request.url.path, _credential_of(request), request.url.query)
    watch.projects = getattr(request.state, "confined_to", None)
    watch.subject = getattr(request.state, "subject", None)

    def _reads_product() -> bool:
        """As the credential stands at its last check, not as it stood when the stream opened."""
        scopes = _scopes_of(watch.subject) if watch.subject is not None else None
        return can_product and (scopes is None or actions.PRODUCT in scopes)

    conversation = getattr(actor, "conversation", "") or ""
    person = owner_of(conversation) if is_private(conversation) else ""

    opened = object()  # this connection, for the snapshot only it is told
    # what a narrowed stream that resumes nothing has not been told yet is told even when only
    # another product changed it: this reader has no earlier frame for it to repeat
    untold: set[tuple] | None = set() if start is None else None

    def _sends(record: dict, members: frozenset[str]) -> dict | None:
        """The envelope this reader is sent for `record`, or None."""
        if record.get("only_reader") not in (None, opened):
            return None
        if record.get("only_person") and record["only_person"] != person:
            return None
        if record["source"] == "/api/product/stream" and not _reads_product():
            return None
        envelope = record["envelope"]
        if product:
            about = (envelope["kind"], envelope.get("project"), *sorted(envelope["data"]))
            first = untold is not None and about not in untold
            envelope = event_follow.narrowed(
                {**record, "before": None} if first else record, product, members)
            if first and envelope is not None:
                untold.add(about)
        if envelope is None or (card_ref and not _event_about_card(envelope, card_project,
                                                                   card_ref)):
            return None
        return envelope

    async def gen():
        feed = event_feed.feed()
        seen = feed.latest() if start is None else start
        follower = event_follow.follower()
        follower.join(opened, actor if can_product else None,
                      (card_project, card_ref) if card_ref else None)
        try:
            await follower.open(opened, seen, fresh=start is None)
            async for frame in _told(feed, seen):
                yield frame
        finally:
            follower.leave(opened)

    async def _told(feed, seen: int):
        while True:
            members: frozenset[str] | None = frozenset()
            if product:
                try:
                    members = await asyncio.to_thread(event_follow.members_of, product)
                except Exception as exc:  # noqa: BLE001 — read again before anything is passed
                    log.warning("the event stream could not tell %s's projects (%s)", product,
                                type(exc).__name__)
                    members = None
            records, expired = feed.after(seen) if members is not None else ([], False)
            sent = False
            if expired:
                resync = feed.resync_frame(product)
                seen = int(resync["id"])
                yield (f"id: {resync['id']}\ndata: {json.dumps(resync, sort_keys=True)}\n\n")
                sent = True
            else:
                for record in records:
                    seen = record["seq"]
                    envelope = _sends(record, members)
                    if envelope is not None:
                        if envelope["kind"] == "said":
                            speaker = envelope["data"].get("speaker")
                            envelope = {**envelope, "data": {
                                **envelope["data"],
                                "mine": bool(speaker) and speaker == actor.id}}
                        yield (f"id: {record['id']}\ndata: "
                               f"{json.dumps(envelope, sort_keys=True)}\n\n")
                        sent = True
            if not sent:
                yield ": hb\n\n"
            await asyncio.sleep(EVENT_STREAM_TICK)

    return _event_stream(request, gen(), watch)


@app.post("/api/temporal/jobs", dependencies=_AUTH)
async def temporal_start(body: NewJob, request: Request) -> dict:
    """Launch a durable job into Temporal (needs a worker running). A mapping onto the `start`
    action (C-23) with `durable=True`."""
    outcome = await actions.perform("start", by=_actor(request), project=body.project,
                                    issue=body.issue, sandbox=body.sandbox, promote=body.promote,
                                    durable=True)
    _raise_unless_ok(outcome)
    return {"ok": True, "workflow_id": outcome.data.get("workflow_id")}


class ScanResult(BaseModel):
    """`POST /api/projects/{project}/scan` — the card numbers it started, left, saw and found."""

    model_config = ConfigDict(extra="allow")

    started: list[str]
    skipped: list[str]
    todo: list[str]
    running: list[str]
    message: str


class ProdApprovalResult(BaseModel):
    """`POST /api/temporal/approve/...` — the approval reached the parked workflow."""

    model_config = ConfigDict(extra="allow")

    ok: Literal[True]
    signaled: Literal[True]


@app.post("/api/projects/{project}/scan", dependencies=_AUTH, response_model=ScanResult,
          responses=_detail_refusals())
async def scan_now(project: str, request: Request) -> dict:
    """Scan this project's board TO-DO column right now — the 'don't wait for the 3-min tick'
    button. A mapping onto the `scan` action (C-23); the implementation (and the three defects
    that made it non-trivial to get right) lives in `beeverforge/actions/catalog.py`."""
    outcome = await actions.perform("scan", by=_actor(request), project=project)
    _raise_unless_ok(outcome)
    return {"started": outcome.data.get("started", []), "skipped": outcome.data.get("skipped", []),
            "todo": outcome.data.get("todo", []), "running": outcome.data.get("running", []),
            "message": outcome.message}


class ProjectChanged(BaseModel):
    """The HTTP receiver's body: the platform's own "project P changed", never a vendor's event
    shape."""

    project: str


@app.post("/hooks/project-changed", include_in_schema=False)
async def project_changed_receiver(request: Request) -> dict:
    """The `http` trigger row's authenticated receiver: `{"project": "P"}` with the deployment's
    trigger credential as `Authorization: Bearer <secret>` starts the same `scan` action the
    poller starts work through. A caller without the credential is refused before its body is
    read, and the polling schedule stays in place as the fallback."""
    from beeverforge.adapters.trigger.registry import build_trigger

    trigger = build_trigger()
    if not getattr(trigger, "receiver", False):
        raise HTTPException(status_code=404,
                            detail="no HTTP trigger receiver is configured — set "
                                   "BEEVERFORGE_TRIGGER=http and BEEVERFORGE_TRIGGER_TOKEN")
    authorization = request.headers.get("authorization", "")
    given = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    if not trigger.authorised(given):
        log.warning("BEEVERFORGE_TRIGGER_REFUSED a caller without the receiver's credential was "
                    "refused on POST /hooks/project-changed")
        raise HTTPException(status_code=401, detail="unauthorized")
    raw = await request.body()
    try:
        loaded = json.loads(raw) if raw else None
    except ValueError:
        raise RequestValidationError([{"type": "json_invalid", "loc": ("body",),
                                       "msg": "JSON decode error", "input": {}}]) from None
    try:
        body = ProjectChanged.model_validate(loaded)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from None
    project = str(body.project or "").strip()
    if not project:
        raise HTTPException(status_code=400, detail="project is empty — name the project that "
                                                    "changed")
    outcome = await trigger.project_changed(project)
    _raise_unless_ok(outcome)
    return {"ok": True, "trigger": trigger.kind, "project": project, "message": outcome.message,
            **dict(outcome.data)}


@app.post("/api/temporal/approve/{project}/{issue}", dependencies=_AUTH,
          response_model=ProdApprovalResult, responses=_detail_refusals())
async def temporal_approve(project: str, issue: str, body: PromoteBody, request: Request) -> dict:
    """Authenticated prod approval delivered as a durable signal to the parked workflow (D-12) —
    the human-in-the-loop path of the runtime. A mapping onto the `approve_prod` action (C-23)."""
    outcome = await actions.perform("approve_prod", by=_actor(request), project=project,
                                    issue=issue, version=body.version, approver=body.approver,
                                    password=body.password, proof=body.proof,
                                    comment=body.comment)
    if refusal := _refused_approval(outcome):
        return refusal
    return {"ok": True, "signaled": True}


class ActBody(BaseModel):
    action: str  # "resume" | "skip"
    choice: str = ""  # a DecisionRequest option key, when the park carried options


@_read("/api/decisions", read_models.DecisionsRead)
async def decisions(request: Request = None) -> object:
    """Every job currently PARKED on a human decision, with its question + options — the
    headless feed a panel, a Slack bot, a Telegram bot, or `curl` all read to present the choice
    (API-first: the panel is just one client). POST the picked key back to /api/temporal/act."""
    tv, addr, ns = _temporal_or_503()
    try:
        client = await tv.connect()
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail=f"durable engine unreachable: {str(exc)[:150]}"
        ) from exc
    out: list[dict] = []
    actor = _request_actor(request)
    jobs = _kept(await tv.list_jobs(client, ns, **_engines_cut(actor)), actor)
    for j in jobs:
        act = j.get("action") or {}
        if act.get("decision"):
            out.append({"project": j.get("project"), "issue": j.get("issue"),
                        "title": j.get("title"), "state": j.get("state"),
                        "decision": act["decision"]})
    if not out and any(j.get("unread") for j in jobs):
        # none that answered, and one that did not (#145): it may be the one that asks
        raise HTTPException(status_code=503, detail="a running job did not answer, so whether it "
                                                    "waits for a decision is not known")
    return _list_answer(actor, out)


# ── the panel's reports, published through the sink (#641) ──────────────────────────────────────
#
# THE BODY IS THE ROUTE'S OWN. Each model reads the route that answers it, through the read model
# that route declares, so a consumer of the sink and a reader of the panel see the same fields; and
# each reads ONLY its own route — publishing the jobs copy does not pay the floor's box read.
# `None` is "could not be read": a route that refuses (the engine did not answer) or raises.

async def _body_of(route, model: type[BaseModel]) -> object | None:
    try:
        body = route()
        if asyncio.iscoroutine(body):
            body = await body
        return model.model_validate(body).model_dump(mode="json", exclude_unset=True)
    except Exception as exc:  # a refusal and a failure are both "could not read"
        log.warning("panel: %s could not be read to be published (%s)",
                    getattr(route, "__name__", "a route"), str(exc)[:160])
        return None


def panel_models_to_publish() -> list:
    """The four models and how each is read. Each route is looked up when it is READ, not when this
    is built, so the body is always the one the route answers now."""
    from beeverforge.observability import panel_models as pm

    async def floor():
        return await _body_of(lambda: floor_state(), read_models.FloorRead)

    async def jobs():
        return await _body_of(lambda: asyncio.to_thread(list_jobs), read_models.JournalJobs)

    async def held():
        return await _body_of(lambda: attention(), read_models.JournalJobs)

    async def parked():
        return await _body_of(lambda: decisions(), read_models.DecisionsRead)

    return [pm.PanelModel(pm.FLOOR, floor), pm.PanelModel(pm.JOBS, jobs),
            pm.PanelModel(pm.ATTENTION, held), pm.PanelModel(pm.DECISIONS, parked)]


def _panel_state_dir() -> Path:
    """Where what was published is remembered: under the deployment's journal root, beside the
    registry this process drives when none is named."""
    configured = (os.environ.get("BEEVERFORGE_LOG_DIR") or "").strip()
    root = Path(configured).expanduser() if configured else ProjectRegistry().path.parent / "logs"
    return root / "_panel_models"


def _the_boards_cadence() -> int:
    """How often these are read: the board's own `poll_seconds` (`panel_models.cadence`)."""
    from beeverforge.adapters.board.factory import build_board
    from beeverforge.observability import panel_models as pm

    boards: list[object] = []
    try:
        for project in ProjectRegistry().list():
            if not project.enabled:
                continue
            # no credential is resolved: `poll_seconds` is the row's own constant
            with contextlib.suppress(Exception):
                boards.append(build_board(project, bare=True))
    except Exception as exc:  # an unreadable registry is the unwatched cadence
        log.warning("panel: could not read the registry for the cadence (%s)", str(exc)[:160])
    return pm.cadence(boards)


_panel_publisher: PanelPublisher | None = None
#: The loop the panel serves on, set while it serves: an action performed on another thread
#: schedules its publication here instead of waiting for the next cadence.
_panel_loop: asyncio.AbstractEventLoop | None = None


def the_panel_publisher() -> PanelPublisher:
    """This process's publisher of the panel's models, built once."""
    global _panel_publisher
    if _panel_publisher is None:
        from datetime import UTC, datetime

        from beeverforge.observability import panel_models as pm
        from beeverforge.observability.registry import deployment_metrics_sink

        _panel_publisher = pm.PanelPublisher(
            panel_models_to_publish(), sink=deployment_metrics_sink,
            state_dir=_panel_state_dir, clock=lambda: datetime.now(UTC),
            cadence_seconds=_the_boards_cadence)
    return _panel_publisher


#: How long a round that failed waits before the next, in seconds.
_PANEL_RETRY_SECONDS = 60


async def _publish_the_panel_models() -> None:
    """Publish on the cadence until cancelled. NEVER RAISES: a publication is telemetry, and the
    panel is never taken down for it."""
    while True:
        every = _PANEL_RETRY_SECONDS
        try:
            publisher = the_panel_publisher()
            await publisher.round()
            every = max(1, publisher.last_cadence)  # the one the round looked up
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # said, and tried again next round
            log.warning("panel: publishing its models failed (%s)", str(exc)[:160])
            every = _PANEL_RETRY_SECONDS
        await asyncio.sleep(every)


def _publish_after(name: str) -> None:
    """A core action ran and succeeded: publish what it changed, once (`PanelPublisher.changed`).
    Scheduled on the running loop and never awaited here, so the action's answer does not wait."""
    publisher = the_panel_publisher()

    async def go() -> None:
        try:
            await publisher.changed()
        except Exception as exc:  # telemetry never fails the work it describes
            log.warning("panel: publishing after %s failed (%s)", name, str(exc)[:160])

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # ANOTHER THREAD'S ACTION: hand it to the loop the panel serves on, when there is one
        served = _panel_loop
        if served is None or served.is_closed():
            return  # no panel serving: the cadence reads it next round
        asyncio.run_coroutine_threadsafe(go(), served)
        return

    task = loop.create_task(go())
    publisher.tasks.add(task)  # held until done, or the loop may drop a task nothing references
    task.add_done_callback(publisher.tasks.discard)


class TemporalActResult(BaseModel):
    """The legacy decision route's actual success body, including an absent choice as null."""

    model_config = ConfigDict(extra="allow")

    ok: Literal[True]
    action: Literal["resume", "skip"]
    choice: str | None
    message: str


class TemporalActRefusal(BaseModel):
    """The action's sentence, as rendered by FastAPI's HTTPException handler."""

    detail: str


@app.post(
    "/api/temporal/act/{project}/{issue}",
    dependencies=_AUTH,
    response_model=TemporalActResult,
    responses={
        status: {"model": TemporalActRefusal, "description": "The action was refused."}
        # An unknown action (400), and every status an action's own refusal is mapped to.
        for status in sorted(
            {400, *(_STATUS[code] for code in actions.CODES if code != actions.OK)})
    },
)
async def temporal_act(project: str, issue: str, body: ActBody, request: Request) -> dict:
    """Single-line strict (ADR-0010): the operator's (or a bot's — same API) decision on a
    PARKED job — 'resume' (re-run / retry a rate-limit now / proceed with a chosen option) or
    'skip' (set the card aside). `choice` is the DecisionRequest option key when the park asked a
    question.

    A MAPPING NOW, not an implementation (C-23). It keeps its URL and its response shape because
    front ends and ADR-0010 both name them, and it forwards to the same `resume`/`skip` rows the
    Slack bot and `beeverforge act` reach. That is the whole point: this route and the Slack verb used to
    be two independent pieces of code for one decision, and the panel's `choice` — the key of the
    option the job actually offered — existed on this side only."""
    if body.action not in ("resume", "skip"):
        raise HTTPException(status_code=400, detail="action must be 'resume' or 'skip'")
    params: dict[str, object] = {"project": project, "issue": issue}
    if body.action == "resume":
        params["choice"] = body.choice or ""
    outcome = await actions.perform(body.action, by=_actor(request), **params)
    _raise_unless_ok(outcome)
    return {"ok": True, "action": body.action, "choice": body.choice or None,
            "message": outcome.message}


# ── the whole catalog, by name (C-23) ────────────────────────────────────────────────────────────
#
# ONE ROUTE FOR EVERY ACTION, so a new action is reachable from HTTP the moment it is catalogued —
# rather than the moment somebody remembers to write a route for it. That "the moment somebody
# remembers" is exactly how the two front ends came to disagree: `ack` was written for Slack and
# never for here, `enable` and `scan` here and never for Slack, and nothing in either codebase
# could notice.
#
# The named routes above and below stay, because URLs are a contract and ADR-0010 publishes some of
# them. They are mappings onto the same rows, and a test asserts each one reaches the row it claims.

class ActRequest(BaseModel):
    """Whatever the action takes. Free-form on purpose — the catalog owns the parameter list and
    `perform` checks it in both directions (missing AND unexpected), so a typed model here would be
    a second copy of that list, drifting from the first."""

    params: dict[str, object] = {}


@_read("/api/product/projects", read_models.ProductProjectsRead)
def product_projects(request: Request = None) -> object:
    """The projects that have a product role, for a credential that may not list the rest.

    THE SURFACE NEEDS A WAY IN. A product credential is refused `/api/projects` — that is the
    jobs dashboard and the whole point of scoping it — so without this a business analyst can
    only reach their own page by being handed an exact URL, and landing anywhere else shows them
    a row of 403s. Names and nothing else: which clients this deployment runs is not a thing a
    requirements author needs, and `/api/projects` carries box health, board coordinates and the
    forge for every one of them.

    THE SAME RULE THE ROWS USE, not a second one. `catalog._product_module` reads a missing
    `enabled` as TRUE — a project that declares `product:` at all has the role on — and a list
    that defaulted the other way would hide projects the actions then happily served, which is
    the "fix one, forget the neighbour" shape this codebase keeps paying for."""
    actor = _request_actor(request)
    return _list_answer(actor, [{"name": p.name} for p in ProjectRegistry().list()
                                 if _visible(actor, p.name) and _has_product_role(p)])


def _has_product_role(project) -> bool:
    """Whether a project has a product role: it declares `product:`, and does not turn it off. The
    one rule both the product owner's list and their read of a board ask (#562) — the gate's
    `_the_product_owners_board`."""
    cfg = getattr(project, "product", None)
    return cfg is not None and bool(getattr(cfg, "enabled", True))


# ── FILES A PERSON HANDS THE PRODUCT ROLE (#336) ─────────────────────────────────────────────────
#
# The bytes come as the request's BODY, named in a header — no multipart form, so no parser of one
# is added to the panel — and are read only up to the limit, whatever `Content-Length` claims. A
# file belongs to the conversation it was sent in: it is stored bound to it
# (`product/attachments.py`) and served back only to a person that conversation belongs to.


def _attachment_conversation(request: Request, proj) -> tuple[str, str]:
    """The conversation a request about a file is for — the page's `room` or `session`, resolved
    by the socket's own rule (`product_chat.conversation_for`)."""
    from beeverforge.api import product_chat

    q = request.query_params
    asked = {"room": str(q.get("room", "1")).lower() not in ("0", "false", "no"),
             "session": str(q.get("session", "") or ""),
             "thread": str(q.get("thread", "") or "")}
    return product_chat.conversation_for(_actor(request), proj, asked)


@_read("/api/product/{project}/attachments", read_models.AttachmentLimitsRead,
       refusals={404: _NO_SUCH_PROJECT})
def product_attachment_limits(project: str, request: Request) -> dict:
    """What a message may carry, said BEFORE a file is sent — the types the rows read, the largest
    file and how many at once — and, for a conversation the page names (`room`, `session`), the
    files sent in it and which of them were filed into the product."""
    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    proj = _project_or_404(project)
    out = {"accept": files.accepted_suffixes(), "max_bytes": files.max_bytes(),
           "max_per_message": files.MAX_PER_MESSAGE}
    if "room" in request.query_params:
        key, _why = _attachment_conversation(request, proj)
        out["files"] = files.listed_in(product_key(proj), key) if key else []
    return out


@app.post("/api/product/{project}/attachments")
async def product_attachment_upload(project: str, request: Request) -> JSONResponse:
    """Keep one file for a message in a conversation of this person's — `{ok, id, name, type,
    size}`, or `{ok: false, message}` with the sentence the person is shown. It is their draft
    until a message they send carries it."""
    from urllib.parse import unquote

    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    proj = _project_or_404(project)
    actor = _actor(request)
    try:
        key, why = _attachment_conversation(request, proj)
    except HTTPException as exc:
        code = next((c for c, status in _STATUS.items() if status == exc.status_code),
                    actions.FAILED)
        await asyncio.to_thread(
            actions.audit, "product_say", by=actor, project=proj.name,
            outcome=actions.refused(code, str(exc.detail)))
        raise
    # ADMITTED AS `product_say` ON THE CONVERSATION IT RESOLVES TO (#1173), BEFORE THE BODY IS
    # READ: a refused upload stores no file. One audit line leaves for either outcome, and it
    # never carries the file's name.
    got = actions.admit(actions.CATALOG["product_say"], by=actor, project=proj.name,
                        project_grants=proj, on={"conversation": key})
    if not got.allowed:
        out = actions.refused(got.code, got.why, reason=got.reason,
                              **({"role": got.role} if got.reason == actions.NOT_ROLE else {}))
        await asyncio.to_thread(
            actions.audit, "product_say", by=actor, project=proj.name, outcome=out)
        return _catalog_refusal(out)
    if not key:
        out = actions.refused(actions.DENIED, why)
        await asyncio.to_thread(
            actions.audit, "product_say", by=actor, project=proj.name, outcome=out)
        return JSONResponse({"ok": False, "message": why}, status_code=403)
    name = unquote(request.headers.get("x-attachment-name", "") or "")[:1024]
    limit = files.max_bytes()
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            said = (f"{files.clean_name(name)} is larger than the "
                    f"{limit // (1024 * 1024) or 1} MB a file may be here")
            await asyncio.to_thread(
            actions.audit, "product_say", by=actor, project=proj.name,
                          outcome=actions.refused(actions.INVALID, said))
            return JSONResponse({"ok": False, "message": said}, status_code=413)
    try:
        kept = await asyncio.to_thread(files.keep_draft, product_key(proj), conversation=key,
                                       owner=files.draft_owner(actor), name=name,
                                       data=bytes(body))
    except files.Refused as refused:
        await asyncio.to_thread(
            actions.audit, "product_say", by=actor, project=proj.name,
                      outcome=actions.refused(actions.INVALID, str(refused)))
        return JSONResponse({"ok": False, "message": str(refused)}, status_code=400)
    await asyncio.to_thread(
            actions.audit, "product_say", by=actor, project=proj.name, outcome=actions.done(""))
    return JSONResponse({"ok": True, **kept.as_dict()})


# ── A HANDOFF FROM ANOTHER MACHINE (#263) ────────────────────────────────────────────────────────
#
# The archive is the request's BODY, as a file a person hands the product role is: admitted before
# it is read, read only up to the contract's bound whatever `Content-Length` claims, kept while one
# row reads it and removed however that ends.


async def _handoff_upload(row: str, request: Request, project: str = "") -> JSONResponse:
    from beeverforge.actions.catalog import handoff_target
    from beeverforge.contracts.handoff import MAX_ARCHIVE_BYTES
    from beeverforge.product import handoff_door

    actor = _actor(request)
    named = {"project": project} if project else {}
    got = actions.admit(actions.CATALOG[row], by=actor, project=project)
    out = None
    if not got.allowed:
        out = actions.refused(got.code, got.why, reason=got.reason,
                              **({"role": got.role} if got.reason == actions.NOT_ROLE else {}))
    elif project:
        _, out = await asyncio.to_thread(handoff_target, project)
    if out is not None:
        await asyncio.to_thread(actions.audit, row, by=actor, project=project, outcome=out)
        return _catalog_refusal(out)
    held = await asyncio.to_thread(handoff_door.new_upload)
    try:
        size = 0
        with open(held, "xb") as sink:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_ARCHIVE_BYTES:
                    said = f"the archive is larger than the {MAX_ARCHIVE_BYTES} bytes taken here"
                    await asyncio.to_thread(
                        actions.audit, row, by=actor, project=project,
                        outcome=actions.refused(actions.INVALID, said))
                    return JSONResponse({"ok": False, "message": said, "detail": said,
                                         "code": actions.INVALID}, status_code=413)
                sink.write(chunk)
        outcome = await actions.perform(row, by=actor, archive=held.name, **named)
    finally:
        held.unlink(missing_ok=True)
    if not outcome.ok:
        return _catalog_refusal(outcome)
    return JSONResponse({"ok": True, "message": outcome.message, "code": outcome.code,
                         "data": dict(outcome.data)})


@app.post("/api/product/handoff/check", dependencies=_AUTH)
async def product_handoff_check(request: Request) -> JSONResponse:
    """The dry run: the .zip as the body, the verdict and its findings back. Keeps nothing."""
    return await _handoff_upload("product_handoff_check", request)


@app.post("/api/product/{project}/handoff", dependencies=_AUTH)
async def product_handoff_submit(project: str, request: Request) -> JSONResponse:
    """The .zip as the body, into this product's import inbox; answers the reference."""
    return await _handoff_upload("product_handoff_submit", request, project)


@app.get("/api/product/{project}/attachments/{ident}")
def product_attachment(project: str, ident: str, request: Request) -> Response:
    """A file sent in one of this person's conversations, or one they attached there and have not
    sent, back to them — an image shown, anything else downloaded; nothing is ever rendered as a page on the panel's origin."""
    from urllib.parse import quote

    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    proj = _project_or_404(project)
    key, _why = _attachment_conversation(request, proj)
    found = files.find(product_key(proj), conversation=key, ident=ident) if key else None
    if found is None and key:
        found = files.draft(product_key(proj), conversation=key, ident=ident,
                            owner=files.draft_owner(_actor(request)))
    data = files.data_of(product_key(proj), found) if found else None
    if found is None or data is None:
        raise HTTPException(404, "no such file in this conversation")
    suffix = PurePosixPath(found.name).suffix.lower()
    image = files.IMAGES.get(suffix)
    return Response(content=data, media_type=image or "application/octet-stream", headers={
        "Content-Disposition": f"{'inline' if image else 'attachment'}; "
                               f"filename*=UTF-8''{quote(found.name)}",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "private, max-age=300"})


@app.get("/api/product/{project}/documents/file/{path:path}")
def product_document_file(project: str, path: str) -> Response:
    """One of the product's documents, downloaded as it is in the context repository (#336) —
    never rendered on the panel. Only a document the ingestion recorded is served, admitted by the
    rule every path into the repository is (`documents.ingest.admitted`: no climbing out, nothing
    hidden, no link out of the tree); whoever may read the product may download any of them.

    READ AS THE INGESTION READS (review of #345): `read_document` never follows a link and reads
    only a regular file, so a link committed in the repository serves nothing — the route does not
    rest on remembering what `admitted` covers."""
    from urllib.parse import quote

    from beeverforge.actions import catalog
    from beeverforge.product.documents.ingest import admitted, read_document
    from beeverforge.product.documents.store import Store
    from beeverforge.product.key import product_key

    proj = _project_or_404(project)
    if path not in (Store(product_key(proj)).index().get("paths") or {}):
        raise HTTPException(404, "no such document in the product")
    module, _proj, bad = catalog._product_module(project)
    ctx = module.context() if not bad else None
    root = Path(ctx.docs_path) if ctx and ctx.docs_path else None
    clean, why = admitted(root, path) if root else ("", "the context repository is not here")
    if not clean:
        raise HTTPException(404, why or "no such document in the product")
    data, why = read_document(root, clean)
    if data is None:
        raise HTTPException(404, why)
    name = PurePosixPath(clean).name
    return Response(content=data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
                             "X-Content-Type-Options": "nosniff",
                             "Content-Security-Policy": "default-src 'none'; sandbox",
                             "Cache-Control": "private, no-store"})


@_read("/api/product/{project}/system", read_models.SystemRead, refusals={
    404: "no project of that name in this deployment — one with no product role is answered "
         "alike"})
def product_system(project: str) -> dict:
    """One product's SYSTEM LAYER (#1002, ADR-0052 D17): the sources read, the components, the
    links between them, the HTTP and gRPC interfaces with their operations, the events, the
    databases and their schemas, the queues, the infrastructure, the decision records, and every
    thing that could not be derived — as the knowledge refresh published it at `.okf/system/` in the
    product's context repository.

    READ, NEVER DERIVED. Deriving checks out every source the product declares; this reads the map
    the refresh published (`render.read_published`), from the context repository's checkout the
    product's own reads use (`load_product_context`, the product page's status read included) — so
    what a client is shown is what the product role finds in its view. Each GET fetches that
    checkout, as every product read does (a clone on a host's first read), and nothing else is
    written: no repository is pushed to, no impediment is filed (the module's `context()` would file
    one), no index is opened.

    EVERY ENTRY CITED, NAMES ONLY. Each entry carries where it came from — the repository, the file,
    the commit, a line where the format has one — and no field holds the value of a variable: the
    map holds names (`knowledge/system/contracts.py`), and what is answered is the map read back
    through its own models, so nothing a hand added beside them in a file is.

    NEVER AN EMPTY MAP FOR ONE THAT IS NOT KNOWN. `state` says whether the map was read
    (`published`), is not there yet (`not-published`) or could not be read (`unreadable` — its
    files, or the context repository that holds them), `why` says it in a sentence, and the map's
    fields are null unless it was read. A source the refresh could not check out is in the map: a
    source whose `missing` says why, and a `source-unreadable` entry of `not_derived`.

    A PROJECT WITH NO PRODUCT ROLE is answered in the very words an unknown project is, before its
    context repository is looked for — nothing is checked out for a project the role never reads,
    and which projects a deployment runs outside the product area is not a product credential's to
    learn (`_no_such_project`, the rule the product's search follows)."""
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.knowledge.system.refresh import system_subpath
    from beeverforge.knowledge.system.render import (
        SCOPE_LIMIT,
        UNREADABLE,
        Published,
        read_published,
    )
    from beeverforge.product.key import product_key
    from beeverforge.product.loader import load_product_context

    proj = _project_or_404(project)
    if not _has_product_role(proj):
        raise _no_such_project(project)
    where = system_subpath().as_posix()
    ctx = load_product_context(
        proj, token=forge_token_for(proj) or deployment_forge_token(proj) or "")
    if not ctx.docs_path:
        found = Published(UNREADABLE, f"the system map cannot be read: the context repository "
                                      f"is not reachable — {ctx.reason or 'no reason was given'}")
        read_from = None
    else:
        found = read_published(ctx.docs_path, where)
        read_from = {"repo": proj.product.docs_repo, "path": where, "commit": ctx.docs_commit,
                     "line": 0}
    out = {"project": proj.name, "product": product_key(proj), "state": found.state,
           "why": found.why, "read_from": read_from}
    if found.system is not None:
        out.update(found.system.model_dump(by_alias=True, mode="json"),
                   derived_key=found.derived_key, scope_limit=SCOPE_LIMIT)
    return out


@_read("/api/product/{project}/documents", read_models.DocumentsRead,
       refusals={404: _NO_SUCH_PROJECT})
def product_documents(project: str, request: Request) -> dict:
    """The product's context repository as its ingestion found it (#269 slice 1): how many
    documents were read, and EVERY ONE THAT COULD NOT BE, with its type, its audience and why.

    NEVER SILENT IS A SCREEN, NOT A LOG LINE (#269 point 8). A protected PDF, a format no row
    reads, an image nobody could describe — each is a document that exists and says nothing, and
    the person who put it there is the one who can fix it. A reason in the worker's log reaches
    nobody who can.

    THE SAME READ THE ROLE'S FACTS ARE WRITTEN FROM (`documents.overview`, rendered as
    `documents.md` by the read model), so a document the panel lists as unreadable is one the role
    knows exists and could not read. Under `/api/product/`, so a product credential may read it.
    `checked_at` is None before the first pass: nothing read yet is not the same as nothing there.

    EVERY DOCUMENT IS LISTED TO EVERY CREDENTIAL THAT MAY READ THE PRODUCT (the product owner's
    decision of 2026-09-25): whoever talks to the product role may read everything the product
    exposes, internal documents included — the product credential no longer gets a count where
    the floor's gets names."""
    from beeverforge.product.documents.ingest import overview
    from beeverforge.product.key import product_key

    proj = _project_or_404(project)
    try:
        return {"project": proj.name,
                **overview(product_key(proj), internal=True)}
    except (OSError, ValueError) as exc:
        log.error("the document records of %s could not be read: %s", proj.name, exc)
        raise HTTPException(status_code=503, detail="the document records could not be read — "
                                                    "which documents are unreadable is unknown, "
                                                    "not none. Try again in a moment.") from exc


@_read("/api/product/{project}/guidelines", read_models.GuidelinesRead, alias=False, refusals={
    404: "no project of that name in this deployment — one with no product role is answered "
         "alike",
    503: "which guidelines the project declares could not be read — unknown, not none"})
def product_guidelines(project: str) -> dict:
    """The project's OWN GUIDELINES: the documents its manifest names in `docs.guidelines`, in the
    order it names them, each with its text, and the commit they were read at — the head of the
    project's base branch, never a job's branch nor a working tree. What the executor and the
    reviewer are held to, for a client that writes the project's cards.

    A DOCUMENT THAT COULD NOT BE READ COSTS ITSELF: it is listed with `error`, and the others are
    answered. A path that leads out of the repository is refused that way, and never read. One too
    long to send is listed with its `size` and neither `text` nor `error`: a document is sent up to
    64,000 characters, and the whole answer up to 800,000 bytes (`product/project_guidelines.py`).

    UNKNOWN IS A 503, never an empty list nor an older answer: a repository that cannot be reached,
    a base branch that is not there or cannot be told, a manifest that cannot be read. A project
    that declares no guideline is answered an empty list."""
    from beeverforge.product import project_guidelines

    proj = _project_or_404(project)
    if not _has_product_role(proj):
        raise _no_such_project(project)
    try:
        return project_guidelines.read(proj)
    except project_guidelines.NotRead as exc:
        raise HTTPException(status_code=503, detail=f"the guidelines of {proj.name!r} could not be "
                                                    f"read: {exc}. Which it declares is unknown, "
                                                    f"not none.") from exc


#: WHAT THE DESCRIPTION SAYS OF A SEARCH'S `q` AND `limit` (#988, review): the index's own bounds —
#: `retrieval.QUERY_CHARS`, `retrieval.KNOWLEDGE_LIMIT` and `retrieval.KNOWLEDGE_MAX` — spelled here
#: because a declaration is read when this module is imported, and the product package only when a
#: route asks for it (every import of it in this file is lazy). The route ENFORCES the index's own
#: constants, never these; `tests/test_the_product_search_read_model.py` is red the day the two
#: differ, so the description cannot drift from what the read does.
_SEARCH_QUERY_CHARS = 300
_SEARCH_LIMIT = 8
_SEARCH_MAX = 50


@_read("/api/product/{project}/search", read_models.ProductSearchRead, refusals={
    400: f"`q` is longer than {_SEARCH_QUERY_CHARS} characters",
    404: "no project of that name in this deployment — one with no product role is answered "
         "alike"})
def product_search(
        project: str,
        q: Annotated[str, Query(
            description=f"what to look for, at most {_SEARCH_QUERY_CHARS} characters — a longer "
                        f"one is refused (400); a blank one finds nothing and asks nothing",
            json_schema_extra={"maxLength": _SEARCH_QUERY_CHARS})] = "",
        limit: Annotated[int, Query(
            description=f"how many hits, best first: {_SEARCH_LIMIT} when absent, and clamped to "
                        f"1…{_SEARCH_MAX} — a limit past either end is read as that end, never "
                        f"refused")] = _SEARCH_LIMIT) -> dict:
    """Search one product's KNOWLEDGE — its requirements, the decisions recorded in its documents,
    the documents themselves and its board's cards — and nothing a conversation said (#988).

    `q` is the query and `limit` how many hits, both declared parameters of the query string, each
    described with its bounds. Each hit carries its `kind` (requirement, decision, document or
    card), its `source` (a document's path or a card's ref), its `product`, a `snippet`, where it is
    (`locator`), the date it carries, and its `rank` within this product's results, best first.

    THE PRODUCT OWNER'S OWN SEARCH, FOR ANY CLIENT. The ranking is the one a turn is answered in —
    the same hybrid pipeline, lexical then semantic, an exact-term tier first
    (`product/index/search.py`) — so a search box on the panel and the product owner's turns agree.
    Under `/api/product/`, so a product credential may read it; who may read it is the deployment's
    policy, as for any read, and the product's own people read everything it exposes (the product
    owner's decision of 2026-09-25, as the documents screen reads them), internal documents
    included.

    WHAT IT NEVER RETURNS: a line of a conversation or a model's distillate of one, private or not —
    `retrieval.search_knowledge` narrows the read to the kinds a product publishes
    (`index.items.PUBLISHED_KINDS`). A product whose semantic stage is degraded says so in
    `degraded`, never silently; the search runs under no product semaphore, and a slow one is
    logged.

    THE OWNER'S GUARDS, AND THE READ'S OWN (review of #989). A blank `q` finds nothing and asks
    neither the embedder nor the index; a deployment that turned retrieval off says so in
    `degraded` and searches nothing (`retrieval.search_knowledge`). A `q` longer than
    `retrieval.QUERY_CHARS` — the most of a query the found file repeats — is refused before the
    embedder sees it or the lexical stage turns it into a disjunction of every token. And a project
    with no product role is refused before its index is opened — opening it creates the index's
    directory, or drops and rebuilds a corrupt file, for a project the role never reads — and in
    the very body an unknown project is (`_no_such_project`): which projects a deployment runs
    outside the product area is not a product credential's to learn, as at the gate's board
    read."""
    from beeverforge.product.index import retrieval
    from beeverforge.product.key import product_key

    proj = _project_or_404(project)
    if not _has_product_role(proj):
        raise _no_such_project(project)
    if len(q) > retrieval.QUERY_CHARS:
        raise HTTPException(status_code=400, detail=f"a search is at most {retrieval.QUERY_CHARS} "
                                                    f"characters, and this one is {len(q)} — ask "
                                                    f"with fewer words")
    found = retrieval.search_knowledge(proj, text=q, limit=_search_limit(limit))
    product = product_key(proj)
    return {
        "project": proj.name,
        "product": product,
        "query": q,
        "degraded": found.degraded,
        "searched": found.searched,
        "hits": [{"kind": hit.kind, "source": hit.source, "product": product,
                  "title": hit.title, "snippet": hit.text, "locator": hit.locator,
                  "date": hit.date, "rank": rank}
                 for rank, hit in enumerate(found.hits, start=1)],
    }


def _search_limit(asked: int) -> int:
    """The `limit` a knowledge search asks for, clamped to `1…KNOWLEDGE_MAX` so one read cannot ask
    the index to rank everything it holds. Not a number is the framework's to refuse: `limit` is a
    declared integer."""
    from beeverforge.product.index import retrieval

    return max(1, min(retrieval.KNOWLEDGE_MAX, asked))


def _no_such_project_body(project: str) -> dict:
    """The 404 of `GET /api/v1/may` for an unknown project or one the caller may not see (#1172):
    the routes' own sentence, and the one code only this read adds."""
    return {"detail": _no_such_project(project).detail, "code": "no_such_project"}


def _may_see_project(project, scopes, has_product: bool) -> bool:
    """Whether this credential may see `project` at all (#1172): a product-only credential does
    not see a project with no product role. A confinement (#1175) is answered before this, by the
    gate."""
    if scopes is not None and actions.PRODUCT in scopes and actions.FLOOR not in scopes:
        return has_product
    return True


def _may_card_reference(card: str, *, has_product: bool) -> tuple[str, str]:
    """`(ref, problem)` for `card` in `GET /api/v1/may` (#1174): digits only on a project with a
    product, as `product_board`'s `card` is; `_clean_ref`'s shape on a floor project."""
    raw = (card or "").strip()
    if has_product:
        if (not raw or not raw.isdigit() or len(raw) > actions._ISSUE_MAX):
            return "", actions._clean_ref(raw)[1] or (
                "that is not a card reference — digits only, e.g. 87")
        return raw, ""
    return actions._clean_ref(raw)


def _may_step_up_on() -> bool:
    """Whether a production approval still needs a fresh step-up on this deployment (#42)."""
    try:
        from beeverforge.actions.catalog import _step_up_window

        return _step_up_window() != 0
    except Exception as exc:  # noqa: BLE001 — an unreadable setting fails closed
        log.warning("could not read the step-up window (%s); a production row stays marked",
                    type(exc).__name__)
        return True


async def _may_card(project, ref: str) -> tuple[dict | None, JSONResponse | None]:
    """The card's requester, read ONCE for the whole `GET /api/v1/may?card=` answer (#1174). A
    card the board does not hold is `no_such_card`; a board that cannot be read is 503 naming it,
    never an answer without the card."""
    import asyncio

    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.credentials import deployment_tracker_token, tracker_token_for
    from beeverforge.runtime import predecessors

    try:
        token = tracker_token_for(project) or deployment_tracker_token(project)
        tracker = build_tracker(project, token=token)
        ticket = await asyncio.to_thread(tracker.get_ticket, ref.lstrip("#"))
    except Exception as exc:  # noqa: BLE001 — a board that cannot be read is a 503
        # A HOSTED TRACKER SAYS "NO SUCH CARD" IN ITS OWN WORDS, not with a `KeyError`; a missing
        # program or file is the read failing, never the card missing
        if not isinstance(exc, FileNotFoundError) and predecessors.not_found(exc):
            return None, JSONResponse({"detail": f"there is no card {ref!r} on this board",
                                       "code": "no_such_card"}, status_code=404)
        log.warning("the board of %s could not be read for a card: %s", project.name,
                    str(exc)[:160])
        return None, JSONResponse({"detail": f"the board of {project.name} could not be read "
                                             f"({str(exc)[:120]}) — try again",
                                   "code": "unavailable"}, status_code=503)
    requester = str(getattr(ticket, "requester", "") or "")
    if not requester:
        from beeverforge.adapters.tracker.parse import requester_fields

        requester = str((requester_fields(getattr(ticket, "raw", "") or "")
                         or {}).get("requester", "") or "")
    return {"ref": ref, "requester": requester}, None


async def _may_question(project: str, token: str, actor, scopes) -> tuple[dict | None,
                                                                          JSONResponse | None]:
    """What `POST /api/messages/{project}/answer` would decide about this caller's answer to the
    question `token`, in the order that route decides it: the area its door asks for, the
    admission, then whether the question is open."""
    import asyncio

    from beeverforge.memory import messages as channel

    wanted = _scope_of_path(f"/api/messages/{project}/answer")
    if scopes is not None and wanted not in scopes:
        # refused at the door, before any question is read: the same for every token
        return {"token": token, "action": "", "allowed": False, "reason": actions.OUT_OF_SCOPE,
                "why": _out_of_area(scopes, wanted)}, None
    try:
        with _readable_store("check that question"):
            questions = await asyncio.to_thread(channel.pending, project)
    except HTTPException as exc:
        return None, JSONResponse({"detail": str(exc.detail), "code": "unavailable"},
                                  status_code=exc.status_code)
    question = next((q for q in questions if q.token == token), None)
    admitted, got = actions.admit_answer(token, getattr(question, "payload", ""), by=actor,
                                         project=project)
    said = {"token": token, "action": admitted.action, "allowed": got.allowed}
    if not got.allowed:
        said.update(reason=got.reason or got.code, why=got.why)
    elif question is None:
        said.update(allowed=False, reason=actions.CONFLICT, why=_QUESTION_NOT_OPEN)
    return said, None


@app.get(API_V1 + "/may", **_reads(read_models.MayRead), responses={
    400: {"model": read_models.NoSuchProjectRead,
          "description": "The card reference is not valid, or a question was asked with no "
                         "project."},
    404: {"model": read_models.NoSuchProjectRead, "description": "No such project or card."},
    503: {"model": read_models.NoSuchProjectRead,
          "description": "A grant source, the board or the waiting questions could not be read."}})
async def what_a_caller_may_do(request: Request, project: str = "", card: str = "",
                               room: str = "", draft: str = "",
                               question: str = "") -> object:
    """`GET /api/v1/may?project=<p>[&card=<ref>][&room=1][&draft=1][&question=<token>]` — what this
    caller may do, from the one admission function `perform` asks.

    `room` is the parameter of the rows that answer by it (`per_param`): with it they answer for the
    project's room. With `draft` too, `product_discard_attachment` answers for taking back a file
    the caller attached there and has not sent. `question` is the `token` of a waiting question: the
    answer then carries `question`, what that answer is admitted as, decided as the answer's route
    decides it.

    `roles` names every role the caller holds on that project, from every grant source; `actions`
    maps every catalogued row to its decision, the reason and the policy's own sentence. Without
    `project`, two kinds of row answer, from the deployment-wide grants: those that name no
    project, and those that register the one they name, as `project_add` does. A grant source the
    policy cannot read refuses the whole read with 503, never a partial answer.
    """
    from beeverforge.policy import authz

    actor = _actor(request)
    subject = actor.subject if getattr(actor, "subject", None) is not None else _subject(request)
    name = (project or "").strip()
    proj = None
    if name:
        try:
            proj = ProjectRegistry().get(name)
        except KeyError:
            return JSONResponse(_no_such_project_body(name), status_code=404)
        except Exception as exc:  # noqa: BLE001 — a registry that cannot be read is unavailable
            log.warning("the registry could not be read for a may answer: %s", str(exc)[:160])
            return JSONResponse({"detail": "the registry could not be read — try again",
                                 "code": "unavailable"}, status_code=503)
        has_product = _has_product_role(proj)
        scopes = _scopes_of(subject)
        if not _may_see_project(proj, scopes, has_product):
            return JSONResponse(_no_such_project_body(name), status_code=404)
    else:
        has_product = False
        scopes = _scopes_of(subject)
    roles, problem = authz.roles_and_problem(subject, proj if proj is not None else None,
                                             env=os.environ)
    # THE APPROVER STORE IS A GRANT SOURCE OF THIS READ (#1172): unreadable, the whole read is
    # refused, while `perform` refuses only the rows that need `approver`. Asked of nobody, so one
    # entry that is not a hash costs only its own login
    if not problem:
        unread = authz.approver_store_problem(None, os.environ)
        problem = f"the approver store could not be read — {unread}" if unread else ""
    if problem:
        return JSONResponse({"detail": problem, "code": "unavailable"}, status_code=503)
    asked = (question or "").strip()
    if asked and proj is None:
        return JSONResponse({"detail": "a question is one project's — name the project",
                             "code": "no_project"}, status_code=400)
    on: dict[str, object] | None = None
    by_room = actions.CATALOG.get("product_discard_attachment")
    if proj is not None and has_product and by_room is not None:
        # the conversation `perform` would hand the admission of the row that answers by `room`
        on = await actions._call_context(
            by_room, {"project": proj.name, "room": room, "draft": draft}, actor)
    card_out: str | None = None
    if proj is not None and card:
        ref, bad = _may_card_reference(card, has_product=has_product)
        if bad:
            return JSONResponse({"detail": bad, "code": "bad_ref"}, status_code=400)
        found, refusal = await _may_card(proj, ref)
        if refusal is not None:
            return refusal
        on = {**(on or {}), "ref": ref, "requester": (found or {}).get("requester", "")}
        card_out = ref
    out_actions: dict[str, dict[str, object]] = {}
    for row_name, spec in actions.CATALOG.items():
        if proj is None and not spec.answers_without_a_project:
            continue
        got = actions.admit(spec, by=actor, project=proj.name if proj is not None else "",
                            project_grants=proj, on=on)
        entry: dict[str, object] = {"allowed": got.allowed}
        if not got.allowed:
            entry["reason"] = got.reason or got.code
            if got.why:
                entry["why"] = got.why
        if spec.role == "viewer":
            entry["reads"] = True
        if spec.per_card:
            entry["per_card"] = True
        if spec.per_param:
            entry["per_param"] = spec.per_param
        if spec.step_up and got.allowed and _may_step_up_on():
            entry["step_up"] = True
        out_actions[row_name] = entry
    body = {"project": proj.name if proj is not None else None, "card": card_out,
            "roles": sorted(roles), "actions": out_actions}
    if asked:
        said, refusal = await _may_question(proj.name, asked, actor, scopes)
        if refusal is not None:
            return refusal
        body["question"] = said
    return body


@_read("/api/whoami", read_models.WhoamiRead)
def whoami(request: Request) -> dict:
    """Who this credential is, and which areas it may act in.

    THE ONE READ EVERY CREDENTIAL MAY MAKE, and the reason it exists: a single-page app served
    from a static file cannot know at load time whether the person holding the token is an
    operator or a business analyst — the credential lives in the browser, not in the HTML. Without
    this the page would have to render the operator's dashboard and discover its own scope from a
    row of 403s, which is indistinguishable on screen from a broken deployment.

    `scopes: null` means unscoped — every actor that predates #98, and the answer for an ordinary
    panel token. It is not the same as `[]`, and a front end must not read it as "no areas".

    How this deployment presents itself - what it does not offer, its name, the way back, what
    signing out ends, the theme and the language this person chose - is there only where it is
    known. It decides nothing (`beeverforge/presentation.py`)."""
    from beeverforge.policy import authz

    subject = _with_the_open_deployments_role(_subject(request))
    scopes = _scopes_of(subject)
    projects = _projects_of(subject)
    # WHERE TO END THIS SESSION, when the deployment has a login to end (#33). Null on a token
    # deployment: there is nothing to sign out of, and a page must not draw a door.
    logout = (_sso.LOGOUT_PATH if (_login_provider() is not None or _has_form_login()) else None)
    return {"id": subject.id, "display": subject.display or subject.id or "",
            "known": subject.known,
            "scopes": sorted(scopes) if scopes is not None else None,
            "roles": sorted(authz.roles_of(subject, env=os.environ)),
            "projects": sorted(projects) if projects is not None else None, "logout": logout,
            **presentation.served(subject, logout=logout is not None)}


def _has_form_login() -> bool:
    """`_form_login`, for the one caller that only draws a link. Whoever reaches `whoami` while
    the people store cannot be read was admitted on a credential that needs no store (the gate
    refused everybody else), and what they hold is a token: there is no session to end, so no
    door is drawn — and the gate has already logged the store by name on this very request."""
    from beeverforge.observability.query import StoreUnreadable

    try:
        return _form_login() is not None
    except StoreUnreadable:
        return False


@_read("/api/audit", read_models.AuditRead, refusals={
    400: "a filter was not a valid value — `since` or `until` not ISO-8601, an unknown `outcome`, "
         "or `limit` outside 1 to 1000",
    403: "the credential does not reach the floor, or does not hold the operator role",
    503: "the deployment's metrics store could not be read"})
def audit_read(actor: str | None = None, action: str | None = None,
               project: str | None = None, outcome: str | None = None,
               since: str | None = None, until: str | None = None, limit: int = 100,
               request: Request = None) -> object:
    """The durable audit records: who asked the factory to do what, allowed or refused.

    The same filters and bound as `beeverforge audit` (`observability/audit.py::records`): `actor`
    matches an actor id or display, `action` one action, `project` one project, `outcome` is `ok`,
    `refused` or a refusal code or reason, `since` and `until` are inclusive ISO-8601 bounds, and
    `limit` is 1 to 1000 (default 100), the newest matching records in chronological order. A
    malformed filter is a 400 in one sentence; a store that was named and cannot be read is a 503.
    The route is a read of the floor: a credential scoped to another area is refused by the gate.
    It takes the `operator` role held deployment-wide, which `admin` implies (ADR-0057 D3).
    A confined credential reads the records of its projects only."""
    from beeverforge.observability import audit
    from beeverforge.observability.query import StoreUnreadable
    from beeverforge.policy import authz

    caller = _request_actor(request)
    if caller is not None:
        allowed = authz.may_read_audit(caller.subject, caller.roles)
        if not allowed:
            raise HTTPException(status_code=403, detail=allowed.why)
    try:
        found = audit.records(actor=actor, action=action, project=project, outcome=outcome,
                              since=since, until=until, limit=limit,
                              within=caller.projects if caller is not None else None)
    except audit.FilterError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except StoreUnreadable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    return _list_answer(caller, [record.as_dict() for record in found])


@_read("/api/actions", read_models.ActionsRead)
def list_actions() -> list[dict]:
    """What this deployment can be asked to do — the catalogue a front end renders and a script
    reads. Open (no auth): knowing an action exists is not authority to run it, and a panel that
    cannot list its own capabilities before the operator has pasted a token is a panel that shows
    an empty screen and no explanation."""
    return [
        {"name": s.name, "summary": s.summary, "required": list(s.required),
         "optional": list(s.optional), "needs_admin": s.needs_admin, "role": s.role,
         # WHOSE IT IS, beside whether it needs an admin (#741): a row that changes the deployment
         # itself is refused to every credential scoped to an area, so a screen of one's own can
         # leave it out for a board or a product credential instead of offering a button that
         # answers 403.
         "installation": s.installation,
         # WHAT TO PUT IN EACH PARAMETER, and when to choose this row over its neighbours (#172).
         # Resolved HERE rather than by each front end, because the catalogue is the only thing
         # that knows: a panel or a script inventing a label from the parameter's name is the
         # second definition this card exists to remove. `choose_when` is empty for most rows —
         # only the proposable few are ever offered as a choice — and empty means nobody said,
         # not that the row is interchangeable with its neighbours.
         "params": s.described, "choose_when": s.choose_when or None,
         "available": not s.pending, "still_in": s.pending or None,
         # WHY IT CAN SAY NO (#678, part 3): every refusal of this row carries one of these in
         # `data["reason"]`, so a program branches on a word it was told to expect.
         "refusals": list(actions.reasons(s.name))}
        for s in actions.CATALOG.values()
    ]


class CatalogActionSuccess(BaseModel):
    """The common successful outcome; `data` is owned by the individual catalogued action."""

    ok: Literal[True]
    message: str
    code: Literal[""]
    data: dict[str, object]


class CatalogActionRefusal(BaseModel):
    """A catalogued action's refused outcome, with its sentence also in `detail`."""

    ok: Literal[False]
    message: str
    code: str
    data: dict[str, object]
    detail: str


class CatalogAdmissionRefusal(BaseModel):
    """A refusal before the catalogue is reached, such as an area-scoped credential."""

    detail: str


#: What the gate answers before any action runs: a credential outside its area (403), or an
#: identity provider that cannot be asked (503).
_ADMISSION_REFUSAL_STATUSES = frozenset({403, 503})


#: How long a click may hold its HTTP request open before it is worth a line in the log. Past about
#: a minute and a half something between a browser and the factory cuts a silent connection, and the
#: page then says "not done" about an act that went on and finished; an act that takes longer than
#: this wants to answer first and finish after, and this line is how the next one is found.
SLOW_ACT_SECONDS = 20.0


def _said_when_slow(name: str, seconds: float, via: str) -> None:
    """One WARNING line for an action that kept its request open longer than `SLOW_ACT_SECONDS`,
    greppable as `BEEVERFORGE_ACT_SLOW`. It is written when the action ENDS — a request cut off
    before that is found by its action's own log lines — and it names the action and the front
    that carried it, never its parameters, which can hold a person's words."""
    if seconds > SLOW_ACT_SECONDS:
        log.warning("BEEVERFORGE_ACT_SLOW name=%s seconds=%d via=%s", name, round(seconds), via)


@app.post(
    "/api/act/{name}",
    dependencies=_AUTH,
    response_model=CatalogActionSuccess,
    responses={
        status: (
            {"model": CatalogActionRefusal | CatalogAdmissionRefusal,
             "description": "The action or its admission was refused."}
            if status in _ADMISSION_REFUSAL_STATUSES
            else {"model": CatalogActionRefusal, "description": "The action was refused."}
        )
        for status in sorted(_ACTION_REFUSAL_STATUSES | _ADMISSION_REFUSAL_STATUSES)
    },
)
async def act(name: str, body: ActRequest, request: Request) -> JSONResponse:
    """Run any catalogued action. `POST /api/act/resume {"params":{"project":"x","issue":"12"}}`.

    Returns the Outcome verbatim — `ok`, `message`, `code`, `data` — with the HTTP status mapped
    from `code`, and `detail` mirroring `message` so the panel's existing error handling (which
    reads `d.detail`, the FastAPI convention) works unchanged."""
    by = _actor(request)
    began = time.monotonic()
    try:
        outcome = await actions.perform(name, by=by, **(body.params or {}))
    finally:
        # `getattr`: the route must never fail on HOW it was called — a caller with no `via` (a
        # test double, a door that names none) is still timed, as an unnamed front
        _said_when_slow(name, time.monotonic() - began, getattr(by, "via", "") or "-")
    _forget_after((name or "").strip().lower(), body.params)
    payload: dict[str, object] = {"ok": outcome.ok, "message": outcome.message,
                                  "code": outcome.code, "data": dict(outcome.data)}
    if not outcome.ok:
        payload["detail"] = outcome.message
    return JSONResponse(payload, status_code=_STATUS.get(outcome.code, 200))


# ── a card's preview, on demand (ADR-0050 D6): the three rows, under the prefix both areas read ──


class PreviewActionResult(BaseModel):
    """A preview row's successful outcome, with the preview's `state` beside it."""

    ok: Literal[True]
    message: str
    code: Literal[""]
    data: dict[str, object]
    state: str


class PreviewActionRefusal(BaseModel):
    """A preview row's refused outcome, with its sentence also in `detail`."""

    ok: Literal[False]
    message: str
    code: str
    data: dict[str, object]
    state: str
    detail: str


#: What a preview row's route declares. A 503 can also be the gate's or the engine's `{detail}`,
#: sent before the row runs.
_PREVIEW_ACTION = {
    "response_model": PreviewActionResult,
    "responses": {
        status: (
            {"model": PreviewActionRefusal | HTTPRefusal,
             "description": "The preview row, or the gate before it, refused."}
            if status == 503
            else {"model": PreviewActionRefusal, "description": "The preview row refused."}
        )
        for status in sorted(_ACTION_REFUSAL_STATUSES)
    },
}


@app.post("/api/preview/{project}/{unit}/start", dependencies=_AUTH, **_PREVIEW_ACTION)
async def preview_start(project: str, unit: str, request: Request) -> JSONResponse:
    """Start a preview of this unit — the `preview_start` row, as whoever the panel let in. Under
    `/api/preview/`, which both areas read: the product-scoped person who asked for the change is
    who presses it. A second start while one is starting answers `starting`."""
    return await _preview_act("preview_start", project, unit, request)


@app.post("/api/preview/{project}/{unit}/stop", dependencies=_AUTH, **_PREVIEW_ACTION)
async def preview_stop(project: str, unit: str, request: Request) -> JSONResponse:
    """Take this unit's preview down now, its logs kept — the `preview_stop` row."""
    return await _preview_act("preview_stop", project, unit, request)


@app.post("/api/preview/{project}/{unit}/rebuild", dependencies=_AUTH, **_PREVIEW_ACTION)
async def preview_rebuild(project: str, unit: str, request: Request) -> JSONResponse:
    """Build this unit's preview again from its pull request's head — the `preview_rebuild` row;
    a unit with nothing up is started."""
    return await _preview_act("preview_rebuild", project, unit, request)


@app.post("/api/preview/{project}/{unit}/own_shape", dependencies=_AUTH, **_PREVIEW_ACTION)
async def preview_own_shape(project: str, unit: str, request: Request) -> JSONResponse:
    """Let this unit's preview run its change's own shape, at the digest its card shows, and build
    it again — the `preview_own_shape` row (#348)."""
    return await _preview_act("preview_own_shape", project, unit, request)


async def _preview_act(name: str, project: str, unit: str, request: Request) -> JSONResponse:
    """One of the three rows, its outcome as `/api/act` renders one — `ok`, `message`, `code`,
    `data` (with `state`), `detail` on a refusal — the status mapped from the code. The scope the
    row belongs to (`product`) is checked by `perform`, against the credential that asked."""
    outcome = await actions.perform(name, by=_actor(request), project=project, unit=unit)
    payload: dict[str, object] = {"ok": outcome.ok, "message": outcome.message,
                                  "code": outcome.code, "data": dict(outcome.data),
                                  "state": str(outcome.data.get("state", ""))}
    if not outcome.ok:
        payload["detail"] = outcome.message
    return JSONResponse(payload, status_code=_STATUS.get(outcome.code, 200))


_NO_CACHE = {"Cache-Control": "no-store"}  # nothing answered with this is ever served stale


# ── the login, for a provider that has one (#33) ────────────────────────────────────────────────
#
# THREE ROUTES OUTSIDE `/api/`, so the gate does not stand in front of the door that hands out the
# credential the gate asks for. They are mounted on every deployment and answer BY NAME on the
# ones whose provider has no login page — `local` presents a token, and a 404 that says so is the
# difference between "this deployment does not do SSO" and "the panel is broken".
#
# WHAT A LOGIN LEAVES BEHIND is the provider's own id_token in the cookie the panel already reads,
# for exactly as long as the token is valid. No session table: every request afterwards is
# verified against the issuer's published keys by the same `identify` the gate calls for a local
# token, which is the whole reason the axis was built before the provider (`identity/base.py`).


def _login_provider():
    """The deployment's provider when it can run a login flow, else None — a misconfigured one
    is None too, and the gate has already logged why on every request it refused."""
    from beeverforge.identity import build_identity

    try:
        provider = build_identity()
    except (ValueError, TypeError):
        return None
    if hasattr(provider, "begin_login") and hasattr(provider, "finish_login"):
        return provider
    return None


def _callback_url(request: Request, provider) -> str:
    """As the provider knows it: the configured one, else derived from THIS request. Derived is
    right on a laptop and wrong behind a proxy that terminates TLS (the request arrives as http),
    which is what the variable exists for; a wrong one is refused by the provider, by name, and
    never silently accepted."""
    configured = str(getattr(getattr(provider, "settings", None), "redirect_url", "") or "")
    if configured:
        return configured
    host = request.headers.get("host") or request.url.netloc
    return f"{request.url.scheme}://{host}{_sso.CALLBACK_PATH}"


def _form_login():
    """The local row, when anybody is registered by invitation — the provider whose login is a
    FORM rather than a redirect. None on an SSO deployment, and None on a token deployment where
    nobody has registered yet: a form nobody can fill in is a dead end, not a door.

    RAISES `StoreUnreadable` WHEN IT CANNOT TELL. This asked the row's `login_path`, which is `""`
    both when nobody is registered and when the store could not be read — so the login routes
    answered an outage with "nobody is registered by invitation yet". The store is asked directly
    and each caller says what unreadable means for it."""
    local = _local_provider()
    if local is not None and local.people().has_people():
        return local
    return None


def _people_unreadable(exc: Exception, doing: str) -> PlainTextResponse:
    """The forms' answer when the people store cannot be read: 503, by name, and NOTHING done.

    The three forms used to answer for an empty store instead — "nobody is registered by
    invitation yet", "that is not a registered person, or not their password", "this invitation
    is not one this deployment issued" — each one a sentence about the PERSON that was really a
    fact about the store, and the last one tells somebody holding a good link to go and ask for
    another. The cause stays in the log: this page is read by somebody nobody has identified."""
    log.error("BEEVERFORGE_PEOPLE_UNAVAILABLE %s was refused — the people store could not be "
              "read, and \"could not look\" is not \"nobody\": %s", doing, exc)
    return PlainTextResponse(
        f"{doing} is unavailable: the people registered on this deployment cannot be read right "
        f"now. Nothing was changed and nothing you hold has stopped being valid — try again "
        f"shortly; the operator will find the cause in the panel's log.",
        status_code=503, headers=_NO_CACHE)


def _no_login_page() -> PlainTextResponse:
    """Why there is no login here — and there are two answers, which must not share a sentence:
    a token deployment has no login page by design (404), and an `oidc` row missing a variable
    has one that cannot open yet (503, naming the variable)."""
    from beeverforge.identity import build_identity
    from beeverforge.identity.registry import identity_kind

    try:
        build_identity()
    except (ValueError, TypeError) as exc:
        return PlainTextResponse(f"login unavailable: {exc}", status_code=503)
    return PlainTextResponse(
        f"this deployment's identity provider is `{identity_kind()}`, which has no login page — a "
        f"credential is presented as a token, and nobody is registered by invitation yet. "
        f"`beeverforge people invite <id>` issues a link that registers a person and opens a "
        f"login form here; BEEVERFORGE_IDENTITY=oidc and the provider's variables "
        f"(docs/configuration.md) log in through an identity provider instead.",
        status_code=404)


def _auth_page(title: str, body: str, *, status: int = 200) -> HTMLResponse:
    """The one page the login and the registration share. No script, no fetch: it is the page
    that exists BECAUSE the browser holds no credential yet, so nothing on it may need one."""
    brand = _h(os.environ.get("BEEVERFORGE_PLATFORM_NAME", "BeeverForge"))
    return HTMLResponse(
        f"<!doctype html><html><head><meta charset=utf-8><meta name=viewport "
        f"content=\"width=device-width,initial-scale=1\"><title>{_h(title)} · {brand}</title>"
        f"<style>body{{font:15px/1.5 system-ui,sans-serif;margin:0;background:#f5f5f4;color:#1c1917}}"
        f"main{{max-width:26rem;margin:12vh auto;background:#fff;padding:2rem;border-radius:12px;"
        f"box-shadow:0 1px 3px rgba(0,0,0,.12)}}h1{{font-size:1.15rem;margin:0 0 .25rem}}"
        f"label{{display:block;margin:1rem 0 .3rem;font-weight:600}}input{{width:100%;box-sizing:"
        f"border-box;padding:.55rem .7rem;border:1px solid #d6d3d1;border-radius:8px;font:inherit}}"
        f"button{{margin-top:1.25rem;width:100%;padding:.65rem;border:0;border-radius:8px;"
        f"background:#1c1917;color:#fff;font:inherit;font-weight:600}}.why{{color:#b91c1c;margin:"
        f".75rem 0 0}}.brand{{color:#78716c;font-size:.85rem;margin:0 0 1.25rem}}</style></head>"
        f"<body><main><p class=brand>{brand}</p><h1>{_h(title)}</h1>{body}</main></body></html>",
        status_code=status, headers=_NO_CACHE)


def _login_form(next_path: str, *, why: str = "") -> str:
    return (f"<form method=post action=\"{_sso.LOGIN_PATH}\">"
            f"<input type=hidden name=next value=\"{_h(next_path)}\">"
            f"<label for=id>Who are you</label><input id=id name=id autocomplete=username "
            f"autofocus required>"
            f"<label for=password>Password</label><input id=password name=password type=password "
            f"autocomplete=current-password required>"
            f"{'<p class=why>' + _h(why) + '</p>' if why else ''}"
            f"<button>Sign in</button></form>")


def _register_form(token: str, display: str, *, why: str = "") -> str:
    from beeverforge.identity.people import PASSWORD_MIN_CHARS

    return (f"<form method=post action=\"{_REGISTER_PATH}\">"
            f"<input type=hidden name=invite value=\"{_h(token)}\">"
            f"<label for=display>Your name, as the team will see it</label>"
            f"<input id=display name=display value=\"{_h(display)}\" autocomplete=name required>"
            f"<label for=password>Choose a password (at least {PASSWORD_MIN_CHARS} characters)"
            f"</label><input id=password name=password type=password "
            f"autocomplete=new-password minlength={PASSWORD_MIN_CHARS} required>"
            f"<label for=again>The same password again</label><input id=again name=again "
            f"type=password autocomplete=new-password required>"
            f"{'<p class=why>' + _h(why) + '</p>' if why else ''}"
            f"<button>Register</button></form>")


async def _form_fields(request: Request) -> dict[str, str]:
    """An HTML form's fields, without `python-multipart`: the two forms here are
    urlencoded, and a dependency for parsing two forms is a dependency too many."""
    raw = (await request.body()).decode("utf-8", "replace")
    return {k: v for k, v in parse_qsl(raw, keep_blank_values=True)}


@app.get(_sso.LOGIN_PATH)
def auth_login(request: Request, next: str = "/", step_up: bool = False):
    """Sign in. With `step_up=1`, the identity provider is asked to authenticate the person again
    unless they did so within the deployment's step-up window (five minutes unless the deployment
    sets another, or `0` for none), which a production approval needs."""
    # THE STEP-UP LOGIN a production approval names (`actions/catalog.py::_how_to_step_up`): it
    # asks the issuer for `max_age` equal to the window, so the id_token it leaves carries a fresh
    # `auth_time`. Without it, `begin_login` could carry `max_age` and no route would pass it, so
    # the panel would never ask the issuer to re-authenticate. The local row's form has nothing
    # to ask: its step-up is the password sent with the approval (as `proof`, or in the approval
    # dialog under the person's own name).
    from beeverforge.observability.query import StoreUnreadable

    provider = _login_provider()
    if provider is None:
        try:
            local = _form_login()
        except StoreUnreadable as exc:
            return _people_unreadable(exc, "signing in")
        if local is not None:
            return _auth_page("Sign in", _login_form(_sso.safe_next(next)))
        return _no_login_page()
    asked: dict[str, int] = {}
    if step_up:
        from beeverforge.actions.catalog import _step_up_window

        window = _step_up_window()
        if isinstance(window, str):
            return PlainTextResponse(f"login unavailable: {window}", status_code=503)
        if window:
            # only when there is one to ask (`0` turns the step-up off): a provider added outside
            # the core may not take it
            asked["max_age"] = window
    began = provider.begin_login(callback_url=_callback_url(request, provider), next_path=next,
                                 **asked)
    if isinstance(began, str):
        log.error("BEEVERFORGE_OIDC_LOGIN_FAILED %s", began)
        return PlainTextResponse(f"login unavailable: {began}", status_code=503)
    url, flight = began
    response = RedirectResponse(url, status_code=302, headers=_NO_CACHE)
    # HttpOnly and Lax: the callback ARRIVES as a cross-site navigation from the issuer, and a
    # Strict cookie is not sent on one. Scoped to /auth/ so no other route ever sees it.
    response.set_cookie(_sso.FLIGHT_COOKIE, flight, max_age=_sso.FLIGHT_TTL_SECONDS, httponly=True,
                        samesite="lax", secure=request.url.scheme == "https", path="/auth/")
    return response


@app.get(_sso.CALLBACK_PATH)
def auth_callback(request: Request, code: str = "", state: str = "", error: str = "",
                  error_description: str = ""):
    provider = _login_provider()
    if provider is None:
        return _no_login_page()
    login = provider.finish_login(
        callback_url=_callback_url(request, provider), code=code, state=state,
        flight_cookie=request.cookies.get(_sso.FLIGHT_COOKIE, ""), error=error,
        error_description=error_description)
    if login.refused:
        log.warning("BEEVERFORGE_OIDC_LOGIN_REFUSED %s", login.refused)
        response = PlainTextResponse(f"login refused: {login.refused}", status_code=401)
        response.delete_cookie(_sso.FLIGHT_COOKIE, path="/auth/")
        return response
    log.info("BEEVERFORGE_OIDC_LOGIN %s (%s) logged in", login.subject.id, login.subject.display)
    response = RedirectResponse(login.next_path, status_code=302, headers=_NO_CACHE)
    response.delete_cookie(_sso.FLIGHT_COOKIE, path="/auth/")
    # NOT HttpOnly, deliberately: the page reads it once into localStorage and sends it as a
    # Bearer header from then on, which is how every mutating route already authenticates. The
    # exposure — a script on this origin can read the credential — is the one the panel has had
    # since the shared token lived in localStorage, and this adds none to it.
    _set_credential_cookie(response, request, login.id_token,
                           max_age=login.expires_at - int(time.time()))
    return response


@app.post(_sso.LOGIN_PATH)
async def auth_login_form(request: Request):
    """The local row's login: a registered person, their password, a session (#33)."""
    from beeverforge.observability.query import StoreUnreadable

    try:
        local = _form_login()
    except StoreUnreadable as exc:
        return _people_unreadable(exc, "signing in")
    if local is None:
        return _no_login_page()
    fields = await _form_fields(request)
    next_path = _sso.safe_next(fields.get("next", "/"))
    # the fold `_form_login` just read is the one `login` checks the password against — one
    # store, one read — so there is no second place for this request to meet an unreadable store
    token = local.people().login(fields.get("id", ""), fields.get("password", ""))
    if not token:
        log.info("BEEVERFORGE_LOGIN_REFUSED a sign-in for %r was refused", fields.get("id", "")[:80])
        return _auth_page("Sign in", _login_form(next_path, why="that is not a registered person, "
                                                 "or not their password"), status=401)
    return _session_response(request, next_path, token)


def _session_response(request, next_path: str, token: str) -> RedirectResponse:
    """A session token in the cookie the panel reads, then `next`. Not HttpOnly, for the reason
    `_set_credential_cookie` gives."""
    from beeverforge.identity.people import SESSION_TTL_SECONDS

    response = RedirectResponse(next_path, status_code=303, headers=_NO_CACHE)
    _set_credential_cookie(response, request, token, max_age=SESSION_TTL_SECONDS)
    return response


@app.get(_REGISTER_PATH)
def auth_register(request: Request, invite: str = ""):
    """The one-time link's landing: choose a name and a credential. 404 for a link this
    deployment did not issue, already used or expired — one sentence for all three, on purpose."""
    from beeverforge.observability.query import StoreUnreadable

    local = _local_provider()
    try:
        invitation = local.people().invitation_for(invite) if local is not None else None
    except StoreUnreadable as exc:
        return _people_unreadable(exc, "registering")
    if invitation is None:
        return _no_invitation()
    return _auth_page("Register", _register_form(invite, invitation.display))


@app.post(_REGISTER_PATH)
async def auth_register_form(request: Request):
    local = _local_provider()
    if local is None:
        return _no_invitation()
    from beeverforge.observability.query import StoreUnreadable

    fields = await _form_fields(request)
    try:
        return _redeem(request, local, fields)
    except StoreUnreadable as exc:
        # REFUSED BEFORE ANYTHING IS MINTED. `register` reads the invitation first, so a store
        # that cannot be read raises before a row is written or a session opened — and the link
        # is still good afterwards: a redemption that did not happen did not spend it.
        return _people_unreadable(exc, "registering")


def _redeem(request, local, fields: dict[str, str]):
    """The registration form, against a store that answers. Raises `StoreUnreadable` otherwise —
    from whichever read met it — and its one caller turns that into the named refusal."""
    token = fields.get("invite", "")
    if fields.get("password", "") != fields.get("again", ""):
        invitation = local.people().invitation_for(token)
        if invitation is None:
            return _no_invitation()
        return _auth_page("Register", _register_form(token, fields.get("display", ""),
                                                     why="the two passwords differ"), status=400)
    got = local.people().register(token=token, display=fields.get("display", ""),
                                  password=fields.get("password", ""))
    if isinstance(got, str):
        invitation = local.people().invitation_for(token)
        if invitation is None:
            return _no_invitation()
        return _auth_page("Register", _register_form(token, fields.get("display", ""), why=got),
                          status=400)
    session = local.people().open_session(got)
    log.info("BEEVERFORGE_PEOPLE_REGISTERED %s (%s) registered, vouched for by %s", got.id,
             got.display, got.invited_by)
    if not session:
        return _auth_page("Registered", f"<p>You are registered as <b>{_h(got.id)}</b>. "
                          f"<a href=\"{_sso.LOGIN_PATH}\">Sign in</a>.</p>")
    return _session_response(request, "/", session)


def _local_provider():
    """The local row itself, registered people or not — the registration link is what makes
    the first person, so it cannot wait for `login_path` to say there is one."""
    from beeverforge.identity import build_identity
    from beeverforge.identity.local import LocalIdentity

    try:
        provider = build_identity()
    except (ValueError, TypeError):
        return None
    return provider if isinstance(provider, LocalIdentity) else None


def _no_invitation() -> PlainTextResponse:
    return PlainTextResponse(
        "this invitation is not one this deployment issued, was already used, or has expired — "
        "ask the operator for a new link (`beeverforge people invite <id>`).", status_code=404)


@app.get(_sso.LOGOUT_PATH)
def auth_logout(request: Request):
    """Both halves of the credential: the cookie goes here, the localStorage copy goes in the page
    this answers with — a logout that cleared one would be undone by `boot()` copying the other
    back. A registered person's session is REVOKED in the store, so the token in a copied cookie
    is dead too. The OIDC provider's own session is NOT ended: the next login is the provider's to
    answer, silently or with a prompt, and RP-initiated logout is a later slice of #33."""
    from beeverforge.observability.query import StoreUnreadable

    local = _local_provider()
    if local is not None:
        auth = request.headers.get("authorization", "")
        held = auth[7:] if auth.startswith("Bearer ") else _one_credential_cookie(request)
        try:
            if held and local.people().revoke(held):
                log.info("BEEVERFORGE_LOGOUT a registered person's session was revoked")
        except StoreUnreadable as exc:
            # THE BROWSER IS STILL SIGNED OUT — refusing to clear a cookie because a store is
            # down would keep somebody signed in on a machine they are walking away from. What
            # could not be done is said by name: a COPY of this session stays valid until it
            # expires, and no revocation is written blind, because a revocation row for a
            # session nobody looked up is a row anybody could write (`people.READ_LAST`).
            log.warning("BEEVERFORGE_LOGOUT_NOT_REVOKED the people store could not be read, so "
                        "this session was cleared from the browser and NOT revoked in the store "
                        "— a copy of it stays valid until it expires: %s", exc)
    response = HTMLResponse(
        "<!doctype html><meta charset=utf-8><title>signed out</title>"
        "<script>try{localStorage.removeItem('beeverforge_token')}catch(e){}"
        "location.replace('/')</script>signed out.", headers=_NO_CACHE)
    _clear_credential_cookies(response)
    return response


# ── what a supervisor asks (#681) ───────────────────────────────────────────────────────────────
#
# OUTSIDE `/api/`, so the gate never stands in front of them: a supervisor asks whether the process
# is alive and whether it can work without a credential, and is told nothing a stranger may not
# know (`observability/health.py`). The version is a fact about the deployment and is asked under
# `/api/`, like the rest.

@app.get(health.LIVE_PATH)
async def healthz() -> JSONResponse:
    """`{"alive": true}` while this process serves — read from nothing, so it answers while the
    event loop does, and only then. On the loop on purpose: a sync handler would wait for a free
    thread, and a liveness probe must not fail because every thread is busy."""
    status, body = await health.answer(health.LIVE_PATH)
    return JSONResponse(body, status_code=status, headers=_NO_CACHE)


@app.get(health.READY_PATH)
async def readyz() -> JSONResponse:
    """Whether this panel can work right now: 200, or 503 naming each check that failed —
    `{"ready": false, "checks": {"engine": {"ok": false, "detail": "…"}, …}, "failing": [...]}`.
    Bounded by `health.deadline()`; each dependency is asked at most once per `health.WINDOW_S`,
    one question at a time, and never on a thread of the executor the gate's verdict uses."""
    status, body = await health.answer(health.READY_PATH)
    return JSONResponse(body, status_code=status, headers=_NO_CACHE)


@app.get(health.VERSION_PATH, **_reads(read_models.VersionRead))
def deployment_version(request: Request) -> dict:
    """Which version this deployment runs: the package, the image, the kind of address the engine
    is reached at, and every add-on installed, with its distribution, version, axis and kind.
    `reads` lists the typed reads this core serves, so a front end asks a new read only when it is
    listed. A credential for the product area alone is answered `version` and `reads`, without the
    other keys."""
    # WHAT IS INSTALLED IS THE FLOOR'S TO READ. The caller is the one the gate admitted, and the
    # question is the one the gate asks of a floor path, so a credential the floor refuses is told
    # no more than this. The version is no secret of the floor's: `/openapi.json` says it to
    # anybody. LEFT OUT, NEVER NULL: `image: null` says this process runs outside an image
    subject = request.state.subject  # None on an open deployment, which scopes nobody
    scopes = _scopes_of(subject) if subject is not None else None
    said = (health.version() if scopes is None or actions.FLOOR in scopes
            else {"version": __version__})
    return {**said, "reads": ["may", "may_card", "may_room", "may_question"]}


@app.get(factory_health.PATH, **_reads(read_models.HealthRead))
async def factory_health_read() -> JSONResponse:
    """The factory's state in one answer a monitor can poll and alarm on: the overall status (the
    worst check), the factory's checks and the same checks for every project — each a stable name,
    `ok`/`warn`/`fail`/`unknown`, its value, its threshold, since when and one sentence. Bounded by
    `BEEVERFORGE_HEALTH_DEADLINE`; each source read at most once per window; asking changes
    nothing. Every check is documented in `docs/reference/health.md`.

    ON THE LOOP, AND IT HOLDS NO THREAD OF THE EXECUTOR: every blocking read runs on a thread of its
    own (`factory_health._on_a_thread`), as readiness's checks do. ALWAYS 200 while the answer
    could be made: the status is in the body, which is what a monitor alarms on; a 503 would read
    as "the panel is down" to a check that only looks at the code."""
    return JSONResponse(await factory_health.report(), headers=_NO_CACHE)


def server_words() -> dict:
    """The part of `/api/v1/vocabulary` that is the same on every deployment of a version — what
    `docs/reference/vocabulary.json` holds (`api/vocabulary.py`)."""
    from beeverforge.floor import words
    from beeverforge.product.corpus import status_words

    return {**words.published(), "stream_ended": STREAM_ENDED_EVENT,
            "requirement_statuses": status_words(),
            "not_offered": presentation.published()}


@app.get(VOCABULARY_PATH, **_reads(read_models.VocabularyRead))
def vocabulary() -> dict:
    """The words the server owns — the stations of the line and the states of a job, the kinds of
    ask, the board's stages, the merge gate's answers — and the name this deployment gives its
    panel, so a front end reads them instead of keeping a copy. Every credential may read it."""
    return {"brand": os.environ.get("BEEVERFORGE_PLATFORM_NAME", "BeeverForge"), **server_words()}


def _token_pool_from_env() -> dict:
    """The pool this process can see, with no cloud involved. What a local deployment HAS — the
    `env` row of the token-pool seam, which is also its default."""
    from beeverforge.adapters.agent.token_pool import token_pool

    return token_pool("env")


def _token_pool_meta() -> dict:
    """Agent credential pool for the cockpit: count + ids + auth format, NEVER values.
    Reads the source this deployment DECLARES (`adapters/agent/token_pool.py`: the environment
    unless it says otherwise); degrades to what this process can see in its own env when that
    source will not answer. A token value never leaves here."""
    from beeverforge.adapters.agent.token_pool import token_pool, token_pool_source_kind

    kind = token_pool_source_kind()
    try:
        return token_pool(kind)
    except ValueError as exc:
        # A SOURCE NOBODY INSTALLED is the deployment's configuration (a typo, or the add-on that
        # declares the row absent from the image), not an outage — it was folded into the INFO
        # line below and read as weather. The refusal names what IS known.
        log.warning("the declared token pool source %r is unknown (%s) — reporting the env pool "
                    "until it is corrected", kind, exc)
        return _token_pool_from_env()
    except Exception as exc:  # noqa: BLE001 — a source that will not answer → the env pool, said
        # Worth saying: the env pool and a remote pool can differ, and "how many tokens do we
        # have" answered from the wrong source is the number somebody sizes a night's work
        # against. It used to gate this read on a vendor's cluster variable and a literal
        # parameter path — the first deployment's — so a second deployment's panel queried a tree
        # in another account and read the failure as "a local deployment" (#163).
        log.info("token pool not readable from the %r source (%s) — reporting the env pool "
                 "instead", kind, exc)
        return _token_pool_from_env()


#: How a harness kind reads to a human. A kind with no entry shows its own name, which is right —
#: a new harness must not need this table to be displayed honestly, only to be displayed prettily.
_HARNESS_LABELS = {"claude_code": "Claude Code", "codex": "Codex", "kimi": "Kimi",
                   "opencode": "OpenCode"}


def _auth_credential() -> str:
    """"subscription" | "api key" | "" — WHICH credential the harness will present.

    Read from the environment this process shares with the worker (compose forwards the whole
    `.env.compose` to both). Empty when neither variable is visible here, because the honest
    answer to "which of these two is paying" is sometimes "I cannot see from here"."""
    from beeverforge.adapters.credential_store.registry import lookup

    # A REFUSED SUBSCRIPTION TOKEN IS NOT AN API KEY PAYING (#822): the harness runs on neither
    # then (`claude_code._load_agent_token_pool`), and "I cannot see from here" is the answer.
    subscription = lookup("CLAUDE_CODE_OAUTH_TOKEN")
    if subscription.value:
        return "subscription"
    if not subscription.refused and lookup("ANTHROPIC_API_KEY").value:
        return "api key"
    return ""


def _axes(project: str) -> tuple[str, dict, str]:
    """`(harness, {role: model}, auth route)` for this project — every value RESOLVED.

    Degrades to the deployment defaults if the project cannot be read, because the cockpit is
    informational and must render; but it says the default's real name rather than a vendor's.
    """
    from beeverforge.adapters.agent.registry import harness_kind, known_roles, model_for

    proj = None
    try:
        proj = ProjectRegistry().get(project)
    except Exception as exc:  # noqa: BLE001 — informational surface; render the defaults
        log.warning("panel: no registry entry for %r, showing deployment defaults (%s)",
                    project, str(exc)[:120])

    kinds, models = {}, {}
    # `known_roles()` and not the shipped table: a role this deployment installed as an add-on
    # has a `harness:` / `model:` line of its own, and a cockpit that cannot show it is a line a
    # person cannot check. An add-on role is registered only by the package that invokes it, so
    # every row shown here is one somebody on this deployment runs.
    for role in known_roles():
        try:
            kinds[role] = harness_kind(proj, role)
            models[role] = model_for(proj, role) or "default"
        except Exception as exc:  # noqa: BLE001 — one bad role must not blank the cockpit
            log.warning("panel: could not resolve the %s axis for %r (%s)",
                        role, project, str(exc)[:120])
            kinds[role], models[role] = "?", "default"

    distinct = sorted(set(kinds.values()))
    label = (_HARNESS_LABELS.get(distinct[0], distinct[0]) if len(distinct) == 1
             # MIXED IS THE INTERESTING CASE, so it is said out loud rather than collapsed to the
             # executor's: "an independent reviewer on a different engine" is exactly what the
             # per-role axis is for, and a single name would hide the thing worth seeing.
             else " · ".join(f"{r}:{_HARNESS_LABELS.get(k, k)}" for r, k in sorted(kinds.items())))

    route = ""
    try:
        # DECLARED, not resolved. `resolve_route` reads an ENVIRONMENT, and the panel's container
        # carries none of the discriminating variables (its terraform enumerates them), so asking
        # it here fell through every branch and reported `anthropic` for a Bedrock deployment —
        # a vendor name reached by absence, indistinguishable from a real answer.
        from beeverforge.adapters.agent.routes import declared_route

        route = declared_route(proj)
    except Exception as exc:  # noqa: BLE001
        log.warning("panel: could not resolve the auth route for %r (%s)", project, str(exc)[:120])
    return label, models, route


def _hosted_boards() -> list[str]:
    """`board_names()` for the cockpit, best-effort: a broken add-on must not blank the cockpit,
    and an empty list makes the page drop the clause rather than say something false."""
    try:
        from beeverforge.adapters.board.factory import board_names

        return board_names(hosted=True)
    except Exception:  # noqa: BLE001 — the how-to loses one clause; the cockpit still draws
        log.warning("could not list the boards this deployment can build", exc_info=True)
        return []


@app.get("/api/factory/{project}")
def factory(project: str) -> dict:
    """A project's cockpit: what harness / auth / tokens it runs on, plus deep-links to
    that project's sources of truth (its board, its workflows on the engine, its logs,
    its parameters). Read-only — a place to SEE and jump out to, never to configure."""
    # A REGION IS A CLOUD'S WORD, and this deployment may not have a cloud. The literal
    # `eu-west-2` was shown to an operator who has never configured AWS at all, on a stack that
    # is entirely local and free — which is the product's DEFAULT shape, not a degraded one
    # (2026-08-14: *"I never set up anything on amazon… this scenario here is 100% free"*). Empty means
    # "this installation has no region", and the panel drops the gauge rather than inventing
    # somebody else's.
    region = _region()
    tokens = _token_pool_meta()
    # AND THE LINK OBEYS THE SAME RULE THE COMMENT ABOVE STATES (#163). It ended
    # `or 'eu-west-2'` — inventing the first deployment's region three lines under a sentence
    # promising the panel "drops the gauge rather than inventing somebody else's". No region, no
    # console button: `_links` already drops the ones this deployment cannot honour.
    console = f"https://{region}.console.aws.amazon.com" if region else ""

    # NO ENGINE LINK IS A BUTTON THAT SAYS WHY, never a guess (#183). This started from
    # `https://cloud.temporal.io`, so a deployment with no engine declared — and a log line saying
    # its "engine links" were "hidden" — drew a working button to somebody else's console; and
    # `ui_base()` answered a local port nothing had been started on. An empty base is no link:
    # `jump()` greys the button and its title is the sentence `_links` carries.
    temporal_base, namespace = "", ""
    try:
        from beeverforge.runtime.temporal.view import temporal_config, ui_base

        temporal_base, (_, namespace) = ui_base().rstrip("/"), temporal_config()
    except Exception as exc:  # noqa: BLE001 — the panel renders without the engine links
        log.warning("panel: no Temporal coordinates, engine links hidden (%s)", str(exc)[:120])
    if namespace and temporal_base:
        q = engine_jobs_query(project)
        temporal = f"{temporal_base}/namespaces/{namespace}/workflows?query={q}"
    else:
        temporal = temporal_base

    board = None
    # NOT DEFAULTS — UNKNOWNS. `load_manifest` always raises on the deployed panel: the registry's
    # `repo_path` is a placeholder (`/work/<project>`) that exists only in the Fargate job, so the
    # except branch below fired on every cockpit load and these two literals were what shipped. A
    # project configured `review_mode: blocking` was described to its operator as advisory.
    # WHETHER THIS PROJECT IS PICKED UP AT ALL (#134). `None` = the registry could not be read,
    # which the panel renders as its own sentence — a project whose pickup we cannot check is not
    # a project we may describe as armed.
    pickup: bool | None = None
    single_agent, review_mode = True, ""
    box_image = ""
    try:
        proj = ProjectRegistry().get(project)
        pickup = bool(getattr(proj, "enabled", True))
        box = getattr(proj, "box", None)
        box_image = (getattr(box, "image", None) if box else None) or ""
        # ASKED OF THE BOARD, NOT SPELLED HERE (#162). This built
        # `https://github.com/{orgs|users}/{owner}/projects/{n}` by hand, from GitHub Projects v2
        # vocabulary, on the reference surface of a product sold as vendor-agnostic — so an Azure
        # or Jira deployment's operator got a github.com link to a page that does not exist. The
        # org-vs-user asymmetry that used to live here moved with it, into the adapter that knows
        # which vendor has one.
        board = _board_url(proj) or None
        try:  # the pipeline shape depends on whether this project runs a separate planner
            from beeverforge.loader import load_manifest
            mf = load_manifest(proj)
            single_agent, review_mode = (not mf.planner_stage), mf.review_mode
        except Exception as exc:  # noqa: BLE001 — fall back to the default pipeline shape
            # The cockpit then DESCRIBES A PIPELINE THIS PROJECT MAY NOT RUN, which is worse than
            # describing none: somebody reads stations that never execute.
            log.warning("panel: could not read %s's manifest; showing the default pipeline (%s)",
                        getattr(proj, "name", "?"), str(exc)[:120])
    except Exception as exc:  # noqa: BLE001 — the cockpit is informational
        log.warning("panel: could not resolve the project for the cockpit (%s)", str(exc)[:120])

    # WHAT THIS PROJECT ACTUALLY RUNS ON, resolved — not asserted.
    #
    # `harness` was the literal string "Claude Code" and `models` was read from the process's
    # environment. Both predate the axes being configurable, and both survived the axes becoming
    # configurable, so the cockpit told every reader the same answer whatever the registry said: a
    # project on `harness: opencode` with `model: amazon-bedrock/...` still displayed "Claude Code"
    # and "default". On the surface ADR-0038 calls the REFERENCE one, and about the axis whose
    # entire purpose is being a per-project choice.
    #
    # Per ROLE, because the axis is per role: a deployment that reviews on a different engine from
    # the one that wrote the code is the case the seam exists for, and one string cannot say it.
    harness, models, auth_route = _axes(project)

    return {
        "project": project,
        "harness": harness,
        # the token pool's SHAPE is still worth showing, but it is not the auth story: a Bedrock or
        # gateway deployment has no pool at all, and "unknown" was the honest-but-useless answer
        "auth_format": auth_route or tokens["format"],
        # THE ROUTE IS NOT THE CREDENTIAL, and the panel showed only the route. An operator on a
        # Claude subscription read "anthropic" and could not tell whether the factory was
        # spending his subscription or an API key — two very different bills (2026-08-14:
        # *"não está o tipo subscription"*). Named from the variable that is actually present,
        # and "unknown" when this process cannot see either: a guess about somebody's billing is
        # worse than a blank.
        "auth_credential": _auth_credential(),
        "auth_pool_format": tokens["format"],
        "tokens": tokens,
        # ADR-0014: single-agent projects have no separate planner — the panel drops the plan
        # station and shows one "agent" model instead of "plan · exec".
        # THE FLOOR CARD SAYS WHETHER A CARD IN TO-DO WILL BE PICKED UP, and until now it could
        # only see the poller SCHEDULE — a deployment-wide thing. A project disabled with
        # `enable false` was still described as "goes into production on its own", which is the
        # screen promising work the platform will not do (pilot, 2026-08-17).
        "pickup_enabled": pickup,
        "single_agent": single_agent,
        "review_mode": review_mode,
        "models": models,  # per-role, resolved through the registry (env → project → default)
        # what `project set-box-image` wrote; empty = the deployment's default is in force (#569)
        "box_image": box_image,
        "region": region,
        # THE BOARDS THIS DEPLOYMENT CAN BUILD ON SOMEBODY'S SERVICE, EACH BY ITS ROW'S OWN NAME.
        # The cockpit's how-to spelled three vendors in the page — so an installed add-on's board
        # was missing from the list that says what is supported, and a row shipped tomorrow would
        # be too. The page says what this field says and spells no vendor of its own.
        "hosted_boards": _hosted_boards(),
        # LINKS TO PLACES THIS DEPLOYMENT ACTUALLY HAS. Three of these five addressed an AWS
        # account a compose install does not own — CloudWatch, SSM, ECS — and one of them named
        # a log group from the product's OLD name (`sdlc-sandbox`), so the operator's panel
        # offered four buttons and three led to somebody else's console (2026-08-14). A local
        # deployment keeps the two that are real; the cloud ones appear when there IS a cloud.
        "links": _links(board, temporal, console, region),
        # THE GREYED ENGINE BUTTON'S OWN SENTENCE (#183) — which variable says where the engine's
        # UI is, asked of the definition so the page never spells one of its own. BESIDE `links`,
        # NOT IN IT: `links` is the set of BUTTONS, and the how-to's guard holds every key there to
        # a paragraph that teaches it. A sentence is not a button — it went in as
        # `links["temporal_hint"]` first, and that guard said so.
        "engine_ui_hint": "" if temporal else _engine_ui_unsaid(),
    }


def _build_report() -> dict:
    """Which code each half of this deployment runs — now `namespace.build_agreement`,
    kept here as the web layer's name for it (#144). Moved because the floor ladder and
    the CLI need the same answer, and a second copy is how two surfaces disagree about
    what is running."""
    from beeverforge.namespace import build_agreement

    return build_agreement(PANEL_ROLE)


def _region() -> str:
    """The cloud region this deployment runs in, or `""` when it has no cloud.

    A REGION IS A CLOUD'S WORD. The literal `eu-west-2` was shown to an operator who has never
    configured AWS, on a stack that is entirely local and free — which is this product's DEFAULT
    shape, not a degraded one (2026-08-14). Its own function so the answer can be asserted
    rather than inferred from where it happens to be assigned."""
    return os.environ.get("AWS_DEFAULT_REGION", "") if _boxes_are_remote() else ""


def _links(board: str | None, temporal: str, console: str, region: str) -> dict:
    """The buttons under the project bar — only the ones this deployment can honour."""
    links: dict[str, str | None] = {"board": board, "temporal": temporal}
    if not _boxes_are_remote():
        return links
    # THE PRODUCT'S OWN PREFIX, not a literal: `sdlc-sandbox` outlived the rename here and
    # pointed at a log group no deployment has carried since (`beeverforge/namespace.py` is
    # where that name lives). The deployment's own variables win when it sets them.
    from beeverforge.namespace import BRANCH_PREFIX as _PRODUCT

    group = os.environ.get("BEEVERFORGE_LOG_GROUP") or f"/ecs/{_PRODUCT}-sandbox"
    cluster = os.environ.get("BEEVERFORGE_FARGATE_CLUSTER") or f"{_PRODUCT}-sandbox"
    encoded = group.replace("/", "$252F")
    links["cloudwatch"] = (f"{console}/cloudwatch/home?region={region}"
                           f"#logsV2:log-groups/log-group/{encoded}")
    links["ssm"] = f"{console}/systems-manager/parameters/?region={region}"
    links["ecs"] = f"{console}/ecs/v2/clusters/{cluster}/tasks?region={region}"
    return links


def _board_url(project) -> str:
    """Where a person goes to see this project's board, or `""` — through the board port.

    NEVER RAISES AND NEVER GUESSES. The cockpit is informational: a project with no board, an
    unknown vendor, or a provider that cannot say all resolve to no button, which is honest. A
    link to the wrong host is not — it is a person clicking through to a 404 and concluding the
    platform has lost their board.

    A SCOPED BOARD OPENS HERE. An external provider can own the underlying board while not having
    a URL for just this project's slice of it: Azure Boards owns a team's board, for example,
    while `scope_epic` is a BeeverForge read boundary within that board. `scope_named()` is the
    row's optional, vendor-neutral answer that such a boundary exists. In that case the panel's
    own board route is the only link that shows the same cards the factory reads. An unscoped row
    still sends the person to the provider's own board URL.
    """
    try:
        from beeverforge.adapters.board.factory import build_board

        # NO CREDENTIAL IS RESOLVED HERE, and that is the point: not one of the three `url()`
        # implementations reads a token — they build from coordinates the registry already holds.
        # The first version asked for one anyway, so on an App-authenticated deployment (no PAT in
        # the environment, the documented pilot shape) the panel MINTED a GitHub App installation
        # token on every cockpit load to compose a string, and a mint that failed deleted a link
        # that needs no credential at all. Adversarial review, 2026-08-20. `bare` is how that is
        # said now that a board built with nothing takes the factory's own credential.
        made = build_board(project, bare=True)
        if made is None:
            return ""
        named_scope = getattr(made, "scope_named", None)
        name = str(getattr(project, "name", "") or "").strip()
        if callable(named_scope) and named_scope() and name:
            return f"/p/{quote(name, safe='')}/board"
        return str(made.url() or "")
    except Exception as exc:  # noqa: BLE001 — a missing link never fails a page
        log.warning("panel: could not resolve the board link for %s (%s)",
                    getattr(project, "name", "?"), str(exc)[:120])
        return ""




def engine_jobs_query(project: str) -> str:
    """The engine UI's list filter for `project`'s jobs, quoted for a URL — BeeverForge's ids and,
    until 1.0, OpenFactory 0.7's (`FORMER_WORKFLOW_ID_PREFIX`): a job picked up from 0.7's queue
    keeps the id 0.7 gave it, and a link that filtered it out would show a running job as none."""
    # the package's own constant: `runtime/temporal/__init__.py` imports nothing of the engine's
    from beeverforge.runtime.temporal import FORMER_WORKFLOW_ID_PREFIX

    return quote(f'WorkflowId STARTS_WITH "beeverforge-{project}-" OR '
                 f'WorkflowId STARTS_WITH "{FORMER_WORKFLOW_ID_PREFIX}{project}-"')
