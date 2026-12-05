"""The engine's web UI the compose file starts is a release a current browser can open (#929).

THE PROBLEM THIS FILE GUARDS. `temporalio/ui:2.31.2`, which this stack pinned until #929, answers
every request and shows a BLANK page in Chrome 158 and later (stable 2026-11-17) and in the browsers
built on it. Its page carries a policy in a `<meta>` tag, `script-src 'strict-dynamic' 'sha256-…'`,
and those browsers refuse the app's own `import()` of its entry scripts under it:

    Loading the script '…/_app/immutable/entry/start.….js' violates the following Content Security
    Policy directive: "script-src 'strict-dynamic' 'sha256-…'". The action has been blocked.
    Uncaught (in promise) TypeError: Failed to fetch dynamically imported module: …

Measured on a Brave 158 with a clean profile, against the running stack: the browser asked for `/`
and the page's eight `modulepreload` files and then for nothing, so no log on the server side says
anything is wrong. A Chromium 152 browser opened the same URL and the UI worked, which is why this
arrives with a person's browser update and not with a deployment's. Every "engine" link of the
panel leads to this page.

Upstream fixed it in 2.58.1 (temporalio/ui#4125, #4126): the page asks for `script-src 'self'`.

WHAT THIS HOLDS, AND WHAT IT CANNOT. It holds a floor under the tag in `docker-compose.yml`: an
exact release, no older than the first one that opens. It does not open a browser. The property
that matters is the policy the page sends, and the version is how this file reaches it without a
registry, a daemon or a browser, so it fails on a laptop as it would in CI. The day the floor needs
to move, because a later release breaks in some browser, is a change to `FIRST_RELEASE_THAT_OPENS`
with the measurement beside it.

THE COMPARISON IS NUMERIC, ON PURPOSE. `"2.100.0" < "2.58.1"` is true of two strings, and a floor
read that way would refuse the release it is there to admit. `test_a_release_is_compared_as_numbers`
is that measurement, kept.
"""

from __future__ import annotations

import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SERVICES: dict[str, dict] = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]

#: The engine UI's image, without its tag.
IMAGE = "temporalio/ui"

#: The first release whose page opens in Chrome 158 and later: it asks for `script-src 'self'`
#: instead of `'strict-dynamic'` (temporalio/ui#4126, released in 2.58.1). 2.59.0 was run against
#: this stack's server in a Brave 158 with a clean profile, and every `/api/v1` read answered.
FIRST_RELEASE_THAT_OPENS = (2, 58, 1)

#: An exact release, written as the upstream's tags are: three numbers, no `v`, no suffix. A
#: floating tag (`latest`, `2`, `2.59`) is not a release this file can place above a floor.
EXACT_RELEASE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def _release(tag: str) -> tuple[int, ...] | None:
    """The tag as three numbers, or None when it is not an exact release."""
    match = EXACT_RELEASE.match(tag)
    return tuple(int(part) for part in match.groups()) if match else None


def _opens(tag: str) -> bool:
    release = _release(tag)
    return release is not None and release >= FIRST_RELEASE_THAT_OPENS


def _pinned_tag() -> str:
    """The tag `temporal-ui` is pinned to. Refuses, by name, an image that is not the engine's UI."""
    image = SERVICES["temporal-ui"]["image"]
    name, _, tag = image.partition(":")
    assert name == IMAGE, (
        f"`temporal-ui` runs {image!r}, not {IMAGE}:<tag>. The floor below is that image's.")
    return tag


def test_the_sweep_finds_the_engines_ui():
    """Verify the verifier. A guard over a service that left the file passes over nothing, which is
    how it survives the deletion of its own subject."""
    assert "temporal-ui" in SERVICES, sorted(SERVICES)
    assert _pinned_tag(), "`temporal-ui` names no tag"


def test_the_engines_ui_is_an_exact_release_no_older_than_the_fix():
    tag = _pinned_tag()
    assert _release(tag) is not None, (
        f"`temporal-ui` is pinned to {IMAGE}:{tag}, which is not an exact release (three numbers, "
        f"as upstream writes its tags). A floating tag moves with the registry, so no floor can "
        f"be held under it, and a browser update could blank the UI again with no change here.")
    assert _opens(tag), (
        f"`temporal-ui` is pinned to {IMAGE}:{tag}, older than "
        f"{'.'.join(map(str, FIRST_RELEASE_THAT_OPENS))}. Its page asks for "
        f"`script-src 'strict-dynamic'`, which Chrome 158 and later refuse for the app's own "
        f"`import()` of its entry scripts: the UI answers and shows a blank page "
        f"(temporalio/ui#4125). Every engine link of the panel leads there.")


def test_a_release_is_compared_as_numbers():
    """Verify the verifier, at the edges of the floor and where a string comparison goes wrong."""
    assert not _opens("2.31.2")  # the release this file pinned before #929
    assert not _opens("2.58.0")  # one below the fix
    assert _opens("2.58.1")  # the fix itself
    assert _opens("2.59.0")  # what #929 pins
    assert _opens("2.100.0")  # as strings, "2.100.0" sorts before "2.58.1"
    assert _opens("3.0.0")
    for floating in ("latest", "2", "2.59", "v2.59.0", "2.59.0-rc.1", ""):
        assert not _opens(floating), floating
