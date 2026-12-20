"""The default front end: the page, its routes and its branding, on the API contract alone."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, Response

log = logging.getLogger("beeverforge.panel")
PAGE = Path(__file__).parent / "api" / "panel.html"
_NO_CACHE = {"Cache-Control": "no-store"}
DEFAULT_FRONT_END_ENV = "BEEVERFORGE_DEFAULT_FRONT_END"
_ON, _OFF = ("on", "true", "yes", "1", ""), ("off", "false", "no", "0")
_SAID_NEITHER: set[str] = set()


def default_front_end_on() -> bool:
    value = os.environ.get(DEFAULT_FRONT_END_ENV, "").strip().lower()
    if value in _OFF:
        return False
    if value not in _ON and value not in _SAID_NEITHER:
        _SAID_NEITHER.add(value)
        log.warning("%s=%r is neither on nor off — the default front end stays on",
                    DEFAULT_FRONT_END_ENV, value)
    return True


def _read_panel() -> str:
    brand = os.environ.get("BEEVERFORGE_PLATFORM_NAME", "BeeverForge")
    page = PAGE.read_text(encoding="utf-8").replace("__BRAND__", brand)
    return page.replace("__VOCABULARY__", json.dumps(_panel_vocabulary(), ensure_ascii=False))


def _panel_vocabulary() -> dict:
    from beeverforge.api.events import ENDED
    from beeverforge.product.corpus import status_words
    from beeverforge.runtime.temporal.vocabulary import ATTENTION_STATES, merge_wait_note

    return {"alarm": sorted(ATTENTION_STATES),
            "merge_wait": {"auto": merge_wait_note(True), "human": merge_wait_note(False)},
            "stream_ended": ENDED, "requirement_statuses": status_words()}


def _page() -> Response:
    if not default_front_end_on():
        return JSONResponse({"detail": f"This deployment serves no page: its default front end "
                                       f"is off ({DEFAULT_FRONT_END_ENV}=off)."},
                            status_code=404, headers=_NO_CACHE)
    return HTMLResponse(_read_panel(), headers=_NO_CACHE)


def index() -> Response:
    return _page()


def project_page(project: str, ref: str = "") -> Response:
    """The same single-page app; the client reads the path to focus one project's floor.

    THE DEEPER ADDRESSES ARE DECLARED HERE OR THEY 404 BEFORE THE PAGE CAN READ THEM (ADR-0049
    D6). `/p/x/board` and `/p/x/card/7` are the Board and one card, and a person who bookmarks
    one, or is sent one, must land on it rather than on the server's own not-found — which is
    what a single-page app looks like when only its root is served.

    `/p/x/preview/7` IS THE LINK A CARD'S COMMENT CARRIES (#405): the page opens card 7 and, its
    preview being up, walks into it with a key minted now, for whoever the panel lets in — the
    link itself carries no credential, so it may sit in a tracker for ever."""
    return _page()


def logs_page(project: str = "", issue: str = "") -> Response:
    """The Logs page, and a single run's log at its own address.

    SERVED HERE TOO, not only reachable by clicking. A client-side route that the server does not
    answer works until somebody refreshes the page or pastes the link they were sent — and then it
    is a 404 on a URL the product handed them."""
    return _page()


def product_page(project: str) -> Response:
    """The product role's own surface (#98).

    A SEPARATE ADDRESS, not a tab on the floor, because it is a separate JOB: the person who
    writes what the product must do is not the person who watches jobs run, and the card asks for
    a page "for a BA who has no access to the jobs dashboard". A link to this URL is the whole
    onboarding for somebody holding a product credential.

    Still the same single-page app and the same open HTML shell — the credential lives in the
    browser and every byte of content behind this arrives through `/api/*`, which is gated and
    scoped. Serving different HTML per scope would put an authorization decision in a file that is
    handed out unauthenticated."""
    return _page()


_PAGE_ROUTES = (("/", index), ("/p/{project}/preview/{ref:path}", project_page),
                ("/p/{project}/pr/{ref}", project_page),
                ("/p/{project}/card/{ref:path}", project_page),
                ("/p/{project}/board", project_page), ("/p/{project}", project_page))
_LOG_ROUTES = (("/logs/{project}/{issue}", logs_page), ("/logs/{project}", logs_page),
               ("/logs", logs_page), ("/product/{project}", product_page))


def install_pages(app: FastAPI) -> None:
    for path, endpoint in _PAGE_ROUTES:
        app.add_api_route(path, endpoint, methods=["GET"])


def install_logs(app: FastAPI) -> None:
    for path, endpoint in _LOG_ROUTES:
        app.add_api_route(path, endpoint, methods=["GET"])
