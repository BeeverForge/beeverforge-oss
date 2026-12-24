"""Does this message ASSENT to what the platform just staged? — one table, every surface (#161).

Three hand-rolled vocabularies answered this before: `product/staging.py`, `runtime/slack/bot.py`
and (at phrase level) `actions/floor_intents.py`. The measured drift was `certo` — CORE on the
product channel, allowed-but-not-core on the operator channel, and audited OUT of the floor's
table with a reason ("understood as often as do it"). One word, three answers, same situation:
replying to a question the platform had just staged.

TWO BARS, DECLARED RATHER THAN ACCIDENTAL. The floor's gesture presses a button that MERGES, so
it asks that the whole message BE an assent (`is_bare_assent`). The product and operator channels
approve a staged proposal in conversation, where "sim, pode registrar" is the most Brazilian
confirmation there is, so they ask that every word be catalogued and at least one assert
(`asserts_assent`). Different bars, one vocabulary — which is the only way they can be compared
at all.

THE ADMISSION RULE FOR A NEW ROW, and every existing entry was audited against it: a word is CORE
only if, as the whole of a reply to a staged question, it can mean nothing but assent in EVERY
catalogued language. `ta` is out (British "thanks"); `certo` is out ("understood" as often as "do
it"); `pode ser` is out (it agrees with a suggestion rather than ordering it). A word that fails
is NOT dropped — dropping it lets the other list decide alone — it goes to FILLER, where it may
accompany a yes and never be one.
"""

from __future__ import annotations

import re

#: Single words that ASSERT assent, per language. Adding a language is a row here.
CORE: dict[str, tuple[str, ...]] = {
    "en": ("yes", "yep", "yeah", "sure", "ok", "okay", "confirm", "confirmed", "approved",
           "approve", "agreed", "go", "proceed", "lgtm"),
    # `tá` CARRIES ITS ACCENT ON PURPOSE — see the note beside `ta` in FILLER. It is how a
    # Brazilian answers a yes/no question, and it was dropped into FILLER when these three tables
    # were consolidated (c9096d7, mine): the pilot typing a bare `tá` beside a staged merge button
    # got nothing, and no guard noticed because the assertion was rewritten to `tá bom` in the
    # same commit. Restored with a guard on BOTH halves.
    "pt-br": ("sim", "tá", "isso", "confirmo", "confirma", "confirmado", "claro", "exato",
              "perfeito",
              "beleza", "blz", "fechado", "combinado", "aprovado", "aprovo", "pode", "podes",
              "manda", "bora", "segue", "faz", "faça", "faca"),
}

#: MULTI-WORD assents. They exist because the word tier cannot express them: `vai` alone is a
#: hedge (and, in Portuguese, the future auxiliary — "vai quebrar" is a warning), while `vai lá`
#: is nothing but "go ahead". Matched as a whole message, never searched inside one.
CORE_PHRASES: dict[str, tuple[str, ...]] = {
    "en": ("go ahead", "do it", "ship it", "sounds good", "sure thing", "that's right",
           "thats right"),
    "pt-br": ("pode seguir", "pode ir", "pode prosseguir", "pode mandar", "manda ver",
              "segue o baile", "vai lá", "vá lá", "tá bom", "ta bom", "isso aí", "isso ai"),
}


#: THE SIGNS THAT AGREE with the yes they stand beside, each with the names a chat writes it by
#: (":+1:"). A sign in no row says something more ("yes 👎", "ok ⏳"): no code acts on that yes.
AGREES: dict[str, tuple[str, ...]] = {
    "👍": ("+1", "thumbsup"), "👌": ("ok_hand",), "✅": ("white_check_mark",),
    "✔": ("heavy_check_mark",), "☑": ("ballot_box_with_check",), "💯": ("100",),
    "🙏": ("pray",), "🙌": ("raised_hands",), "👏": ("clap",), "🤝": ("handshake",),
    "💪": ("muscle",), "🚀": ("rocket",), "🎉": ("tada",), "🥳": ("partying_face",),
    "✨": ("sparkles",), "❤": ("heart",), "🙂": ("slightly_smiling_face",), "😊": ("blush",),
    "😀": ("grinning",), "😃": ("smiley",), "😄": ("smile",), "😁": ("grin",), "😉": ("wink",),
}
#: …with the skin a hand may have, and the faces people type.
_AGREEING = re.compile(
    "(?:" + "|".join(AGREES) + ")[\U0001F3FB-\U0001F3FF\uFE0F]*|"
    ":(?:" + "|".join(re.escape(n) for names in AGREES.values() for n in names) + "):"
    r"(?::skin-tone-\d:)?|[:;=]-?(?:\)|d\b)", re.IGNORECASE)

_A_WORD = r"[a-zà-ÿ]+(?:['’][a-zà-ÿ]+)*"
#: A card, a requirement, a number: "acme/web#4", "REQ-0029", "#15".
_A_NAME = r"#?[0-9a-zà-ÿ]+(?:[-_/#.'’][0-9a-zà-ÿ]+)*"
#: The marks of a sentence, each where a sentence has it: not two dots ("yes..." trails off), nor
#: the pieces of a face (":(", "-.-").
_MARKS = r"[\s,!()]|\.(?!\s*\.)|(?<!\s)[:;](?!\S)|[-–—]+(?![.(])"
_WORDS_ONLY = re.compile(f"{_A_WORD}|{_MARKS}", re.IGNORECASE)
_WORDS_AND_NAMES = re.compile(f"{_A_NAME}|{_MARKS}", re.IGNORECASE)


def only_words(text: str, *, names: bool = False) -> str | None:
    """`text` without the signs that agree, or None when anything else stands beside its words: a
    sign that does not agree, a quote, a question, a letter no row here writes, three dots.

    ASKED FIRST BY EVERY READER OF A YES, AND OF "IT WORKED", of the classic role and of a session
    alike. One of them took the words and dropped the rest, so "sim 👎" closed a card. `names` lets
    cards, requirements and numbers stand in it: the caller reads them."""
    left = _AGREEING.sub(" ", text or "")
    return None if (_WORDS_AND_NAMES if names else _WORDS_ONLY).sub("", left) else left


def _flat(table: dict[str, tuple[str, ...]]) -> frozenset[str]:
    """THE UNION, NOT THE CONFIGURED LANGUAGE'S ROW — for the reason #157 measured: the pilot's
    project is configured `en` and he answers in Portuguese, because people reply in their own
    tongue whatever the config says. Keying on the setting would refuse the exact word the card
    was filed about. Safe here because assent is only consulted when something is actually staged,
    and because the message must be made ENTIRELY of catalogued words."""
    return frozenset(w for row in table.values() for w in row)


def core_words() -> frozenset[str]:
    return _flat(CORE)


def core_phrases() -> frozenset[str]:
    return _flat(CORE_PHRASES)


def is_bare_assent(text: str) -> bool:
    """The whole message IS an assent — the FLOOR's bar, because that gesture merges (#156).

    Anchored on purpose: a miss costs a rephrase, a false positive lands a pull request on a
    sentence that was agreement with an opinion. Trailing punctuation is allowed; a question mark
    is left for the caller's own question test, which every other gesture in `floor_intents` goes
    through — a second notion of "this is a question" is how two surfaces come to disagree.
    """
    body = (text or "").strip().rstrip(".!?…").strip()
    if not body:
        return False
    normalised = " ".join(body.lower().split())
    return normalised in core_words() or normalised in core_phrases()
