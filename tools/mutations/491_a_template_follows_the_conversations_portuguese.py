"""A template follows the conversation's Portuguese, in its variant (#491).

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/491_a_template_follows_the_conversations_portuguese.py

Row 1 is the defect as it shipped: `_pick` matched the code exactly, so `pt`, `pt-br` and `pt-PT`
read English. Row 2 puts the European "registado" back into the Brazilian template. Row 3 keeps
the spelling step and drops the base-language one, so `pt` reads English again in a confirmation.
Row 4 puts the confirmation buttons back on their own exact-key lookup, around `_pick`.
Rows 5 to 13 do the same to each other site this change routed through `_pick`, one at a time.

Rows 14 and 15 are the resolver's order: a bare `pt` decided by the table's order (the first fix
of this issue), then two regions of a language with no variant of the product's. Rows 16 to 18
are what the model is told: the dialect rule on its exact key, the rule handed to another region,
and the harness directive naming the code as typed. Rows 19 to 24 put each other reader back on
its own exact match: the tech lead's `pick`, an impediment's title, the repointed-cards notice,
the shipped card layout, the product's own layout, and the language floor's `base`. Rows 25 to 32
put back, one at a time, each European form the scan found in a Brazilian template.

Row 33 lets the product's own layout tier reach for another region, the regression the review of
35594f1 named. Row 34 writes a European form into a shipped `.md` layout, which the scan reads
as text.
"""

TEST = "tests/test_a_template_follows_the_conversations_portuguese.py"

VOICE = "beeverforge/product/voice.py"
TECHLEAD = "beeverforge/techlead/voice.py"
VARIANT = "beeverforge/language/variant.py"
LAYOUT = "beeverforge/org_defaults/cards/template.pt-BR.md"
WRITTEN = "beeverforge/language/written.py"
ROLES = "beeverforge/adapters/agent/roles.py"
IMPEDIMENT = "beeverforge/ops/impediment.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CARDS = "beeverforge/product/cards.py"

PICK = TEST + "::test_pick_resolves_portuguese_by_its_variant"
ORDER = TEST + "::test_a_bare_code_reads_the_products_variant_whatever_the_catalogue_order"
RULES = TEST + "::test_the_model_is_told_to_write_brazilian_portuguese"
REGION = TEST + "::test_the_dialect_rule_never_names_a_variant_nobody_asked_for"
DIRECTIVE = TEST + "::test_the_harness_directive_names_the_variant_of_a_bare_code"
TECH = TEST + "::test_the_tech_lead_speaks_portuguese_however_the_code_is_spelled"
OWN_LAYOUT = TEST + "::test_a_products_own_portuguese_layout_serves_a_pt_conversation"
OTHER_REGION = TEST + "::test_a_products_layout_of_another_region_does_not_displace_the_shipped_one"
FLOOR = TEST + "::test_the_language_floor_reads_a_code_spelled_with_an_underscore"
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


def _european(form: str, file: str, brazilian: str,
              european: str) -> tuple[str, str, str, str, str]:
    return (f"a Brazilian template says the European \"{form}\" again", file, brazilian,
            european, SCAN)


#: The resolver's last four lines (`language.variant.serving`): rows 3 and 14 replace them.
_OWN = ("    own = codes.get(wanted) or codes.get(base) or "
        "(\"\" if region else codes.get(product, \"\"))\n"
        "    if own or not another_region:\n"
        "        return own\n")
_SAME = "    same = sorted(code for code in codes if code.partition(\"-\")[0] == base)\n"
_ANOTHER = "    return codes.get(product) or (codes[same[0]] if same else \"\")\n"


MUTATIONS = [
    ("TODAY'S DEFECT: `_pick` matches the language key exactly", VOICE,
     "    found = catalogue.get(variant.serving(catalogue, language or DEFAULT_LANGUAGE))\n",
     "    found = catalogue.get((language or DEFAULT_LANGUAGE).strip())\n",
     PICK),

    ("a Brazilian template says the European \"registado\" again", TECHLEAD,
     "Obrigada, {who} — registrado no contexto",
     "Obrigada, {who} — registado no contexto",
     SCAN),

    # MOVED with the resolver, from `_variant_key` in product/voice.py to `language.variant`.
    ("the resolver drops every base-language step, so `pt` reads English", VARIANT,
     _OWN + _SAME + _ANOTHER,
     "    return codes.get(wanted, \"\")\n",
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

    ("a bare `pt` reads whichever Portuguese the table lists first", VARIANT,
     _OWN + _SAME + _ANOTHER,
     "    own = codes.get(wanted) or codes.get(base) or \"\"\n"
     "    if own or not another_region:\n"
     "        return own\n"
     "    return next((key for code, key in codes.items() "
     "if code.partition(\"-\")[0] == base), \"\")\n",
     ORDER),

    ("two regions of a language are told apart by the table's order", VARIANT,
     _SAME,
     "    same = [code for code in codes if code.partition(\"-\")[0] == base]\n",
     ORDER),

    ("the dialect rule looks the code up by its exact key", VOICE,
     "    rule = LANGUAGE_RULES.get(variant.serving(LANGUAGE_RULES, "
     "language or DEFAULT_LANGUAGE,\n"
     "                                              another_region=False), \"\")\n",
     "    rule = LANGUAGE_RULES.get((language or DEFAULT_LANGUAGE).strip(), \"\")\n",
     RULES),

    ("a region with no dialect rule of its own is handed another region's", VOICE,
     "                                              another_region=False), \"\")\n",
     "                                              another_region=True), \"\")\n",
     REGION),

    ("the harness directive names a bare code as it was typed", ROLES,
     "    lang = variant.named((language or DEFAULT_LANGUAGE).strip() or DEFAULT_LANGUAGE)\n",
     "    lang = (language or DEFAULT_LANGUAGE).strip() or DEFAULT_LANGUAGE\n",
     DIRECTIVE),

    ("the tech lead's `pick` matches the language key exactly", TECHLEAD,
     "    found = catalogue.get(variant.serving(catalogue, language or DEFAULT_LANGUAGE))\n",
     "    found = catalogue.get((language or DEFAULT_LANGUAGE).strip())\n",
     TECH),

    ("an impediment's title looks the language up by its exact key", IMPEDIMENT,
     "    said = by_language.get(variant.serving(by_language, "
     "getattr(project, \"language\", None)))\n",
     "    said = by_language.get((getattr(project, \"language\", None) or \"\").strip())\n",
     SITES),

    ("the repointed-cards notice looks the language up by its exact key", ACTIVITIES,
     "    table = _pick(_ORPHANS_REPOINTED, language)\n",
     "    table = " + _exact("_ORPHANS_REPOINTED", "language") + "\n",
     SITES),

    ("a shipped card layout is named from the code as it was typed", CARDS,
     "    own = _in_language(name, language, _DEFAULTS)\n",
     "    own = _in_language(name, language)\n",
     SITES),

    ("the product's own card layout is named from the code as it was typed", CARDS,
     "    in_language = _in_language(name, language, theirs, another_region=False)\n",
     "    in_language = _in_language(name, language)\n",
     OWN_LAYOUT),

    ("the language floor reads `pt_BR` as a language of its own", WRITTEN,
     "    return spelled(language).partition(\"-\")[0]\n",
     "    return (language or \"\").strip().split(\"-\")[0].lower()\n",
     FLOOR),

    _european("preciso de saber", TECHLEAD,
              "para avançar preciso saber:", "para avançar preciso de saber:"),
    _european("Registo", TECHLEAD,
              "Registro a resposta no contexto", "Registo a resposta no contexto"),
    _european("está a ser", TECHLEAD, "nada está sendo construído", "nada está a ser construído"),
    _european("registo", TECHLEAD, "responda aqui e eu registro.", "responda aqui e eu registo."),
    _european("pegar no cartão", TECHLEAD,
              "({where}); volto a pegar \"\n                 \"o cartão.",
              "({where}); volto a pegar \"\n                 \"no cartão."),
    _european("pegar no cartão", TECHLEAD,
              "({why}); volto a pegar o \"", "({why}); volto a pegar no \""),
    _european("fica consigo", TECHLEAD,
              "o cartão fica \"\n                 \"com você até",
              "o cartão fica \"\n                 \"consigo até"),
    _european("actual", VOICE, "o comportamento atual em", "o comportamento actual em"),

    ("the product's own layout tier reaches for another region", CARDS,
     "    in_language = _in_language(name, language, theirs, another_region=False)\n",
     "    in_language = _in_language(name, language, theirs)\n",
     OTHER_REGION),

    _european("ficheiro", LAYOUT, "## Fora do escopo", "## Fora do escopo do ficheiro"),
]
