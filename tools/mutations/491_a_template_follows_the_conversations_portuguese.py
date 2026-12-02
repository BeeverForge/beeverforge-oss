"""A template follows the conversation's Portuguese, in its variant (#491).

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/491_a_template_follows_the_conversations_portuguese.py

Row 1 is the defect as it shipped: `_pick` matched the code exactly, so `pt`, `pt-br` and `pt-PT`
read English. Row 2 puts the European "registado" back into the Brazilian template. Row 3 keeps
the spelling step and drops the base-language one, so `pt` reads English again in a confirmation.
Row 4 puts the confirmation buttons back on their own exact-key lookup, around `_pick`.
Rows 5 to 13 do the same to each other site this change routed through `_pick`, one at a time.
"""

TEST = "tests/test_a_template_follows_the_conversations_portuguese.py"

VOICE = "beeverforge/product/voice.py"
TECHLEAD = "beeverforge/techlead/voice.py"

PICK = TEST + "::test_pick_resolves_portuguese_by_its_variant"
SCAN = TEST + "::test_no_pt_br_template_carries_a_european_form"
BREAKDOWN = TEST + "::test_a_breakdown_reads_portuguese_in_a_pt_conversation"
BUTTONS = TEST + "::test_the_confirmation_buttons_read_portuguese_for_pt"
SITES = TEST + "::test_every_routed_site_reads_portuguese_for_pt"


def _exact(catalogue: str, lang: str = "lang") -> str:
    """The lookup as it was before #491: the exact key, else English."""
    return f"({catalogue}.get({lang}) or {catalogue}[\"en\"])"


def _site(what: str, call: str, catalogue: str) -> tuple[str, str, str, str, str]:
    return (f"{what} looks the language up by its exact key", VOICE, call,
            call.replace(f"_pick({catalogue}, lang)", _exact(catalogue)), SITES)


MUTATIONS = [
    ("TODAY'S DEFECT: `_pick` matches the language key exactly", VOICE,
     "    found = catalogue.get(_variant_key(catalogue.keys(), "
     "(language or DEFAULT_LANGUAGE).strip()))\n",
     "    found = catalogue.get((language or DEFAULT_LANGUAGE).strip())\n",
     PICK),

    ("a Brazilian template says the European \"registado\" again", TECHLEAD,
     "Obrigada, {who} — registrado no contexto",
     "Obrigada, {who} — registado no contexto",
     SCAN),

    ("`_pick` drops the base-language step, so `pt` reads English", VOICE,
     "    found = spelled.get(wanted) or spelled.get(base)\n"
     "    return found or next((k for k in keys "
     "if _code_spelled(k).split(\"-\")[0] == base), \"\")\n",
     "    return spelled.get(wanted) or \"\"\n",
     BREAKDOWN),

    ("the confirmation buttons look the language up by its exact key", VOICE,
     "    return _pick(_CONFIRM_LABELS, language)\n",
     "    lang = (language or DEFAULT_LANGUAGE).strip()\n"
     "    return _CONFIRM_LABELS.get(lang) or _CONFIRM_LABELS[DEFAULT_LANGUAGE]\n",
     BUTTONS),

    _site("the receipt", "    options = _pick(_ON_IT, lang)\n    from hashlib", "_ON_IT"),
    _site("the stage line", "    words = _pick(_STAGE, lang).get(stage)", "_STAGE"),
    _site("the announcement's intro", "    named, unnamed = _pick(_INTRO, lang)", "_INTRO"),
    _site("the first move", "    options = _pick(_FIRST, lang)\n    if readiness", "_FIRST"),
    _site("the question for a finding", "    table = _pick(_ASK, lang)", "_ASK"),
    _site("a triage finding", "    words = _pick(_FINDING, lang)", "_FINDING"),
    _site("the triage head", "    with_findings, clean = _pick(_TRIAGE_HEAD, lang)",
          "_TRIAGE_HEAD"),
    _site("the situation", "    w = _pick(_SITUATION, lang)", "_SITUATION"),
    _site("the backlog's trend", "        grew, shrank = _pick(_TREND_WORD, lang)",
          "_TREND_WORD"),
]
