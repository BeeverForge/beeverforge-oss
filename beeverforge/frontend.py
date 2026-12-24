"""The default front end: the panel's page, its addresses and its branding (#561, #22).

IT IS A CLIENT OF THE API AND NO PART OF IT. The page calls only what
`docs/reference/the-front-end-api.md` lists, and what is put into it here is what
`GET /api/v1/vocabulary` publishes to any front end. The API installs these routes and knows
nothing else about them, and nothing here imports the API's app: what a front end needs and the
contract does not give is added to the contract first.

The page itself is `api/panel.html`.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, Response

log = logging.getLogger("beeverforge.panel")

_NO_CACHE = {"Cache-Control": "no-store"}  # the panel HTML changes on every deploy —
# a browser must never serve a stale copy (else "I don't see the change" confusion).

#: THE DEFAULT FRONT END, ON OR OFF (#561). The panel's page is BeeverForge's default front end,
#: and a deployment with screens of its own turns it off: then this process serves the API, its
#: two streams, the sign-in and the previews, and no page. ON BY DEFAULT, so an upgrade keeps the
#: panel it had. The page is served by the routes below and nothing else, and every one of them
#: asks `_page` — a test walks the app's routes so a page added later cannot skip the question.
DEFAULT_FRONT_END_ENV = "BEEVERFORGE_DEFAULT_FRONT_END"
_ON, _OFF = ("on", "true", "yes", "1", ""), ("off", "false", "no", "0")


#: The unreadable values already said in this process: each is logged once (review of #611).
_SAID_NEITHER: set[str] = set()


def default_front_end_on() -> bool:
    """Whether this deployment serves the default front end. A value that is neither on nor off
    keeps it on and says so in the log: a typo must not take the panel away from the people who
    use it, and must not pass in silence either. ONCE PER VALUE AND PROCESS: this is asked on every
    page request, and the same typo said on each of them buries the log it is in."""
    value = os.environ.get(DEFAULT_FRONT_END_ENV, "").strip().lower()
    if value in _OFF:
        return False
    if value not in _ON and value not in _SAID_NEITHER:
        _SAID_NEITHER.add(value)
        log.warning("%s=%r is neither on nor off — the default front end stays on",
                    DEFAULT_FRONT_END_ENV, value)
    return True


#: What a page address answers when the default front end is off.
_NO_FRONT_END = (f"This deployment serves no page: its default front end is off "
                 f"({DEFAULT_FRONT_END_ENV}=off). The API under /api, its streams, the sign-in and "
                 f"the previews are served as always.")


def _page() -> Response:
    """The panel's page, or — with the default front end off — a 404 that says why."""
    if not default_front_end_on():
        return JSONResponse({"detail": _NO_FRONT_END}, status_code=404, headers=_NO_CACHE)
    return HTMLResponse(_read_panel(), headers=_NO_CACHE)


def _read_panel() -> str:
    # Per-deployment branding: each install sets BEEVERFORGE_PLATFORM_NAME (default neutral). The
    # panel ships with a __BRAND__ token so the same code serves any brand without a rebuild.
    brand = os.environ.get("BEEVERFORGE_PLATFORM_NAME", "BeeverForge")
    page = (Path(__file__).parent / "api" / "panel.html").read_text().replace("__BRAND__", brand)
    # AND THE FACTS THE SERVER OWNS (#164). The page carried hand copies of three of them — the
    # attention states, the rate-limit floor and the engine's own merge-wait sentences — and two
    # had already drifted: `ALARM` was missing `paused` AND `awaiting_prod_approval`, so the bar
    # that counts what needs a person did not count a production gate.
    #
    # INJECTED RATHER THAN FETCHED, because a fetch has a failure mode and this does not: a page
    # that renders before its vocabulary arrives would either flash the wrong colours or need a
    # fallback copy, which is the defect coming back through the door marked resilience.
    return page.replace("__VOCABULARY__", json.dumps(_panel_vocabulary(), ensure_ascii=False))


def _panel_vocabulary() -> dict:
    """The server-owned words the page renders — one definition, rendered by a surface (ADR-0038).

    Every entry here was a literal in `panel.html` and every one of them is decided somewhere the
    page cannot see: which states need a person is the engine's list, and what a standing
    pull-request wait is ON is the workflow's own sentence. The rate floor left this table when
    it left core: it is the adapter's own number now and travels on the budget it judges, so the
    page never has to compare a count against a threshold at all.

    READ FROM `vocabulary`, NOT FROM `view` AND `workflow` (#178). Those two import `temporalio` at
    the top, and this runs on EVERY render of the page — so on an install without the `runtime`
    extra the panel process was up and `/` answered 500, under three docstrings that said the panel
    serves without that extra. The words are the same objects; only the module they are reached
    through is one a page can afford.
    """
    from beeverforge.api.events import ENDED
    from beeverforge.product.corpus import status_words
    from beeverforge.runtime.temporal.vocabulary import ATTENTION_STATES, merge_wait_note

    return {
        "alarm": sorted(ATTENTION_STATES),
        "merge_wait": {"auto": merge_wait_note(True), "human": merge_wait_note(False)},
        # The name of the event a stream ends with (#208). The page LISTENS for it by name, and
        # a name spelled twice is a goodbye nobody hears the day one of them is edited.
        "stream_ended": ENDED,
        # What each requirement status means and allows (#1335): the Requirements tab draws its
        # buttons and its legend from this, and the read says the same to any other front end.
        "requirement_statuses": status_words(),
    }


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


def install_pages(app: FastAPI) -> None:
    """The page's addresses. A route's place among the others is its place in the API's
    description, which is why there are two of these rather than one."""
    app.get("/")(index)
    # in the order stacked decorators registered them: the deepest address first
    for path in ("/p/{project}/preview/{ref:path}", "/p/{project}/pr/{ref}",
                 "/p/{project}/card/{ref:path}", "/p/{project}/board", "/p/{project}"):
        app.get(path)(project_page)


def install_log_and_product_pages(app: FastAPI) -> None:
    for path in ("/logs/{project}/{issue}", "/logs/{project}", "/logs"):
        app.get(path)(logs_page)
    app.get("/product/{project}")(product_page)
