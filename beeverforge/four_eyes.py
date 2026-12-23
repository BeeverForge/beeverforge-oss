"""Four eyes on production: the person who asked for a card may not release it.

ONE RULE FOR EVERY ROAD THAT RELEASES. The operator's `approve_prod` and `promote`, the product
role's `product_release`, and the answer a person gives in the conversation all put a change in
front of its users, and each has its own way of saying who may. This asks the one question they
share, and each says the answer in its own words. A rule kept in only some of them is a rule the
requester walks around.

Off by default, so an upgrade changes nothing (`BEEVERFORGE_PROD_FOUR_EYES`).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from beeverforge import requester_record
from beeverforge.contracts.refs import canonical_ref

log = logging.getLogger("beeverforge.four_eyes")

#: Whether a deployment requires four eyes on production.
ENV = "BEEVERFORGE_PROD_FOUR_EYES"

#: Why a release is refused: the approver asked for the card; the core kept nobody it can compare;
#: the approver is nobody the platform knows; the record, or the setting, could not be read.
THE_REQUESTER = "the_requester"
NOBODY_RECORDED = "nobody_recorded"
NOBODY_SIGNED_IN = "nobody_signed_in"
RECORD_UNREADABLE = "record_unreadable"
SETTING_UNREADABLE = "setting_unreadable"


@dataclass(frozen=True)
class Refusal:
    """Why four eyes refuse this release, and the card's ref as the record spells it."""

    why: str
    card: str
    #: for a setting that cannot be read, the sentence that names it and says what to set
    detail: str = ""


def required() -> bool:
    """Whether this deployment requires four eyes. RAISES `ValueError`, with the sentence to say,
    for a value that is neither on nor off: a typo in a guard must not quietly turn it off."""
    raw = (os.environ.get(ENV) or "").strip().lower()
    if not raw or raw in ("0", "false", "no", "off"):
        return False
    if raw in ("1", "true", "yes", "on"):
        return True
    raise ValueError(
        f"{ENV} is {raw!r}, which is neither `on` nor `off`, so it is not known whether a "
        f"production release needs four eyes — set it to `on` or `off` (or `1` or `0`), where "
        f"this deployment sets its environment (tell the operator)")


def refusal(project, card: object, approver: object) -> Refusal | None:
    """Why `approver` may not release `card`, or None when they may (always, with the setting off).

    IDENTITIES ARE COMPARED, by exact equality: the person approving and the requester the core
    recorded when it opened the card. Never the card's text, a display name or how an e-mail is
    spelled. What cannot be compared is refused, never guessed."""
    ref, name = canonical_ref(card), getattr(project, "name", "?")
    try:
        if not required():
            return None
    except ValueError as exc:
        log.error("%s_UNREADABLE production approval refused — %s", ENV, exc)
        return Refusal(SETTING_UNREADABLE, ref, str(exc))
    who = requester_record.identity(approver)
    if not who:
        return Refusal(NOBODY_SIGNED_IN, ref)
    try:
        record = requester_record.read(project, ref)
    except requester_record.Unreadable as exc:
        log.warning("BEEVERFORGE_REQUESTER_RECORD_UNREADABLE project=%s card=%s (%s)", name, ref,
                    str(exc)[:160])
        return Refusal(RECORD_UNREADABLE, ref)
    if record is None or not record.requester:
        return Refusal(NOBODY_RECORDED, ref)
    if record.requester == who:
        log.warning("BEEVERFORGE_FOUR_EYES_REFUSED project=%s card=%s requester=%s approver=%s",
                    name, ref, record.requester, who)
        return Refusal(THE_REQUESTER, ref)
    return None
