"""A correction the platform will refuse is never asked to be confirmed (#994).

Run:  .venv/bin/python tools/mutate.py tools/mutations/994_a_correction_the_platform_refuses_is_never_asked.py

The claims: before a card correction is staged the engine asks the module (`correction_blocked`,
built on `_correction_blocked_by`: closed / requirement / board / "") and answers for a card that
carries out a requirement with the path that exists, and for a closed card or one the role did not
open with the refusal sentence, staging nothing; `correct_card` uses the same predicate; a refusal
after the yes says first that the correction was not applied.

Rows 1-3 are the engine's three outcomes (no question asked at all, the requirement answer, the
other refusals). Rows 4-6 are the predicate: a closed card, the requirement/board split, the
requirement's number. Rows 7-8 are `correct_card` using it, pinned by
`tests/test_card_maintenance.py`. Row 9 is the requirement read from the body. Rows 10-13 are the
refusal after the yes and the sentences the tests pin. Row 14 is the lookup of the card on the real
board, and row 15 the refusal with no detail.
"""

TEST = "tests/test_a_correction_the_platform_will_refuse_is_never_asked_to_be_confirmed.py"

ENGINE = "beeverforge/product/engine.py"
MODULE = "beeverforge/product/module.py"
CONFIRM = "beeverforge/product/confirm.py"
AUTHORING = "beeverforge/product/authoring.py"
VOICE = "beeverforge/product/voice.py"
#: `correct_card` itself is proven by the suite that has always held its refusals
CARD_MAINTENANCE = "tests/test_card_maintenance.py"

MUTATIONS = [
    ("THE DEFECT: the engine never asks the module before it stages the correction", ENGINE,
     '        blocked = getattr(module, "correction_blocked", None)',
     "        blocked = None"),

    ("a card that carries out a requirement is staged for a yes", ENGINE,
     '        if why == "requirement":', "        if False:"),

    ("a closed card or one the role did not open is staged for a yes", ENGINE,
     "        if why:\n            return said(correction_refused(",
     "        if False:\n            return said(correction_refused("),

    ("a closed card is not blocked", MODULE,
     '    if card.state != "open":\n        return "closed"\n    kind = filed_by_the_product_role',
     '    kind = filed_by_the_product_role'),

    ("a card that carries out a requirement is called one the role did not open", MODULE,
     '"" if kind in _WHAT_WAS_ASKED else "requirement" if kind == "requirement" else "board"',
     '"" if kind in _WHAT_WAS_ASKED else "board"'),

    ("the answer does not know which requirement the card follows", MODULE,
     "        return why, carried or 0", "        return why, 0"),

    ("`correct_card` refuses a closed card as a card of the board, not as closed", MODULE,
     '        if blocked == "closed":\n'
     '            return WriteResult(ok=False, refusal=ALREADY_CLOSED',
     '        if False:\n            return WriteResult(ok=False, refusal=ALREADY_CLOSED',
     "tests/test_card_maintenance.py::"
     "test_a_closed_card_is_refused_as_closed_not_as_a_card_of_the_board"),

    ("`correct_card` calls a requirement's card one the role did not open", MODULE,
     '"requirement" if blocked == "requirement" else "board", number=number,',
     '"board", number=number,', CARD_MAINTENANCE),

    ("the requirement a card carries out is not read from its body", AUTHORING,
     "    return int(found.group(1)) if found else 0", "    return 0"),

    ("a refusal after the yes does not say it was not applied", CONFIRM,
     "        return Refused(correction_not_applied(number=entry[\"number\"], why=str(refused),\n"
     "                                              language=lang), refusal=refused.refusal)",
     "        return refused"),

    ("the answer for a requirement's card does not offer the path (realign)", VOICE,
     '"muda nele, que eu proponho o texto novo e, depois de acordado, alinho o cartão a "\n              "ele. Se muda só',
     '"muda nele, que eu proponho o texto novo e, depois de acordado, fim. "\n              "Se muda só'),
    ("the refusal after the yes does not say it was not applied (sentence)", VOICE,
     '"pt-BR": "Não apliquei a correção do {card}: {why}",',
     '"pt-BR": "{card}: {why}",'),

    ("the module does not find the card on the real board", MODULE,
     "(t for t in tickets if t.number == canonical_ref(number)), None)",
     "(t for t in tickets if t.number == \"\"), None)", CARD_MAINTENANCE),

    ("a refusal with no detail ends in a dangling colon", VOICE,
     '    return said if (why or "").strip() else said.rstrip().removesuffix(":").rstrip() + "."',
     "    return said"),
]
