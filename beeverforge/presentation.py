"""How a deployment's panel presents itself: what `whoami` says beside who the caller is.

A deployment that serves the panel behind a front door of its own may not offer every feature,
wants its name on the page, and knows the page the panel was opened from. It says so in the settings
below, and a front end reads the answers in the one read it makes before it draws anything.

IT IS PRESENTATION, NEVER PERMISSION. A feature listed here is not drawn; every route and every
action still answers whoever its role lets in, and refuses whoever it refused. To take something
away from people, take the role away.

A FIELD NOBODY SET IS LEFT OUT, never null: a deployment that sets nothing answers what it always
did. A value this module cannot read is left out too, and `beeverforge doctor` names the setting.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from beeverforge.environ import deployment_setting

#: The features this deployment does not offer, comma-separated: keys of `NOT_OFFERED`.
NOT_OFFERED_ENV = "BEEVERFORGE_PANEL_NOT_OFFERED"
#: The sentence that takes the place of a command, instead of `SHELL_REMEDY`.
SHELL_REMEDY_ENV = "BEEVERFORGE_PANEL_SHELL_REMEDY"
#: What people call this deployment. Neither the panel's title (`BEEVERFORGE_PLATFORM_NAME`) nor the
#: id in the logs and on claimed cards (`BEEVERFORGE_DEPLOYMENT`), which is not renamed for looks.
DEPLOYMENT_NAME_ENV = "BEEVERFORGE_PANEL_DEPLOYMENT_NAME"
#: The page the panel is opened from. ONE ADDRESS, NOT A LIST: nothing in a request chooses it, so
#: there is nothing to allow, and no link to the panel can make it send a person elsewhere.
RETURN_TO_ENV = "BEEVERFORGE_PANEL_RETURN_TO"
#: What Sign out ends, where something in front of the core ends more than the core does.
LOGOUT_ENDS_ENV = "BEEVERFORGE_PANEL_LOGOUT_ENDS"

#: The features a deployment may say it does not offer, and what goes away with each. Published in
#: the vocabulary, so a front end and an operator read one list.
NOT_OFFERED = {
    "preview": "Previews of a change are not offered here: no control starts one and no link "
               "opens one.",
    "register_project": "Projects are not registered from the panel here: no control adds a "
                        "production line.",
    "engine_link": "The engine's own pages cannot be opened from here: no link leads to them.",
    "shell_remedy": "The people here cannot run commands on the server: a remedy that names a "
                    "command gives way to the sentence `whoami` answers in `shell_remedy`.",
}

#: What a person who cannot run a command is told in its place.
SHELL_REMEDY = "Only the people who run this server can fix this. Tell them what this page says."

THIS_SESSION, EVERYWHERE = "this_session", "everywhere"
THEMES = ("system", "light", "dark")

#: A well-formed BCP 47 tag (RFC 5646, 2.1): language, script, region, variants, extensions and
#: private use. `re.ASCII`, or a caseless `s` also matches U+017F.
_LANGUAGE = re.compile(
    r"(?:[a-z]{2,3}(?:-[a-z]{3}){0,3}|[a-z]{4,8})(?:-[a-z]{4})?(?:-(?:[a-z]{2}|[0-9]{3}))?"
    r"(?:-(?:[a-z0-9]{5,8}|[0-9][a-z0-9]{3}))*(?:-[0-9a-wy-z](?:-[a-z0-9]{2,8})+)*"
    r"(?:-x(?:-[a-z0-9]{1,8})+)?", re.IGNORECASE | re.ASCII)
_LANGUAGE_MAX = 64


def published() -> list[dict[str, str]]:
    """`NOT_OFFERED` in the shape the vocabulary answers."""
    return [{"key": key, "meaning": meaning} for key, meaning in NOT_OFFERED.items()]


def served(subject: object, *, logout: bool) -> dict[str, object]:
    """The fields `whoami` adds for this caller: only those there is an answer for. `logout` is
    whether there is a session to end."""
    known, _ = _not_offered()
    address = deployment_setting(RETURN_TO_ENV)
    ends = deployment_setting(LOGOUT_ENDS_ENV)
    said: dict[str, object] = {
        "not_offered": known,
        "shell_remedy": (deployment_setting(SHELL_REMEDY_ENV) or SHELL_REMEDY)
        if "shell_remedy" in known else "",
        "deployment_name": deployment_setting(DEPLOYMENT_NAME_ENV),
        "return_to": address if _is_an_address(address) else "",
        # WHAT THE CORE'S OWN `/auth/logout` DOES, FOR EVERY IDENTITY ROW: it clears this browser's
        # credential and revokes this one session. The person's other sessions go on, and so does
        # the identity provider's. Only something in front of the core can end more.
        "logout_ends": (ends if ends == EVERYWHERE else THIS_SESSION) if logout else "",
        "theme": _theme(getattr(subject, "theme", "")),
        "language": _language(getattr(subject, "language", "")),
    }
    return {name: value for name, value in said.items() if value}


def doctor_line() -> tuple[str, str]:
    """`(what the settings say, what is wrong with them)`, both "" when none is set. An address is
    not repeated: it may carry a password."""
    here = [name for name in (NOT_OFFERED_ENV, SHELL_REMEDY_ENV, DEPLOYMENT_NAME_ENV,
                              RETURN_TO_ENV, LOGOUT_ENDS_ENV) if deployment_setting(name)]
    if not here:
        return "", ""
    known, unknown = _not_offered()
    ends = deployment_setting(LOGOUT_ENDS_ENV)
    wrong = []
    if unknown:
        wrong.append(f"{NOT_OFFERED_ENV} names {', '.join(map(repr, unknown))}, which this version "
                     f"does not know and does not serve: it takes {', '.join(NOT_OFFERED)}")
    if SHELL_REMEDY_ENV in here and "shell_remedy" not in known:
        wrong.append(f"{SHELL_REMEDY_ENV} is not served, because {NOT_OFFERED_ENV} does not list "
                     f"shell_remedy")
    if RETURN_TO_ENV in here and not _is_an_address(deployment_setting(RETURN_TO_ENV)):
        wrong.append(f"{RETURN_TO_ENV} is not served: it must be an absolute http:// or https:// "
                     f"address with a host, and no user name, password, space or backslash")
    if ends and ends not in (THIS_SESSION, EVERYWHERE):
        wrong.append(f"{LOGOUT_ENDS_ENV} is {ends!r}, and it takes {THIS_SESSION} or {EVERYWHERE}: "
                     f"{THIS_SESSION} is served, which is what the core's own sign-out ends")
    if wrong:
        return "WARN — " + "; ".join(wrong), "; ".join(wrong)
    return f"the panel is told what this deployment set in {', '.join(here)}", ""


def _not_offered() -> tuple[list[str], list[str]]:
    """`(the features listed, in the vocabulary's order, what is listed and is no feature)`."""
    listed = [key.strip() for key in deployment_setting(NOT_OFFERED_ENV).split(",")
              if key.strip()]
    return ([key for key in NOT_OFFERED if key in listed],
            [key for key in dict.fromkeys(listed) if key not in NOT_OFFERED])


def _is_an_address(address: str) -> bool:
    """Whether a page may link to it: absolute, http(s), with a host. A space, a control character
    or a backslash is refused BEFORE the parse, because a browser drops or turns them and would
    open another address than the one read here."""
    if not address or "\\" in address or not address.isprintable() or " " in address:
        return False
    try:
        parts = urlsplit(address)
        parts.port  # noqa: B018 - reading it is the check: a port that is no number raises
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname) and "@" not in parts.netloc


def _theme(value: object) -> str:
    """The theme `value` names, or ""."""
    theme = value.strip().lower() if isinstance(value, str) else ""
    return theme if theme in THEMES else ""


def _language(value: object) -> str:
    """The BCP 47 tag `value` is, or "". `pt_BR` is `pt-BR`: OpenID Connect Core 5.1 names the
    underscore as a spelling some providers use."""
    tag = value.replace("_", "-") if isinstance(value, str) else ""
    return tag if len(tag) <= _LANGUAGE_MAX and _LANGUAGE.fullmatch(tag) else ""
