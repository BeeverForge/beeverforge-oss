"""What a line of a conversation asked, recorded with it (`transcript.ASKS_MARK`):

    staged:<token>       a staged act's confirmation — the reply that carried its buttons
    acceptance:<subject> the platform asked whether a delivery, or a release, worked
    card                 the one question a card was held on
    said                 anything else: a line that asks nothing the platform settles

No reader of the words of an answer decides from it: a person's answer is understood by the role,
and a tool settles the question it names (`roles/open_questions.py`).
"""

from __future__ import annotations

STAGED, ACCEPTANCE, CARD, SAID = "staged", "acceptance", "card", "said"
KINDS = (STAGED, ACCEPTANCE, CARD, SAID)


def mark(kind: str, ref: str = "") -> str:
    """What a line records it asked: `kind`, and `:ref` for the one question it asked."""
    if kind not in KINDS:
        raise ValueError(f"a line asks one of {KINDS}, not {kind!r}")
    ref = str(ref or "").strip()
    return f"{kind}:{ref}" if ref else kind


def staged(token: str) -> str:
    """The mark of a line that staged the act `token` — by a digest of it: what is compared is
    which proposal, never its key, which names a conversation and a person."""
    from hashlib import blake2b

    return mark(STAGED, blake2b(str(token or "").encode(), digest_size=8).hexdigest())
