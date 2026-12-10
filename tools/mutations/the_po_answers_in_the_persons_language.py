"""The PO answers in the language the person writes (#1028).

Run:  .venv/bin/python tools/mutate.py tools/mutations/the_po_answers_in_the_persons_language.py

Row 1 is the turn held with the project's language again, the defect itself. Rows 2 to 4 are the
detector: no history for a bare "sim", the history asked before the message, European Portuguese
read as Brazilian. Rows 5 and 6 are the record: cards written in the person's language, the role
not told which language it is recorded in. Row 7 is the model answering in the project's language.
"""

TEST = "tests/test_the_po_answers_in_the_persons_language.py"

ENGINE = "beeverforge/product/engine.py"
LANGUAGE = "beeverforge/product/language.py"
SPOKEN = "beeverforge/language/spoken.py"
MODULE = "beeverforge/product/module.py"
ROLE = "beeverforge/product/role.py"
VOICE = "beeverforge/product/voice.py"
PTPT = "beeverforge/language/pt_pt.py"
PT_TEST = "tests/test_a_pt_pt_reader_gets_pt_pt_platform_sentences.py"
PROJECT = "beeverforge/contracts/project.py"
VARIANT_TEST = "tests/test_a_plain_portuguese_takes_the_installations_variant.py"
GERUND_TEST = "tests/test_the_pt_pt_gerund_rewrite_touches_only_gerunds.py"
TECHLEAD_VOICE = "beeverforge/techlead/voice.py"
SHARED_TEST = "tests/test_a_sentence_is_read_in_the_language_it_is_written_in.py"

MUTATIONS = [
    ("the turn is held with the project's language, as before", ENGINE,
     "    project, module = held_in(project, message, module)\n    try:\n        ex = Exchange",
     "    try:\n        ex = Exchange"),

    ("a bare word forgets what the conversation spoke", SPOKEN,
     "        for earlier in before:\n            found = read(earlier)",
     "        for earlier in ():\n            found = read(earlier)"),

    ("the message is not read, only the history", SPOKEN,
     "    found = read(text)\n    # A SHORT MESSAGE WITH ONE WORD",
     "    found = None\n    # A SHORT MESSAGE WITH ONE WORD"),

    ("European Portuguese is read as Brazilian", SPOKEN,
     "    if european > brazilian:\n        return \"pt-PT\"", "    if False:\n        return \"pt-PT\""),

    ("the card is composed in the person's language", MODULE,
     "        lang = language or recorded(self.project)\n        ctx = self.context()",
     "        lang = language or getattr(self.project, \"language\", None)\n        ctx = self.context()"),

    ("the role is not told which language the record is in", ROLE,
     "                note = record_language_note(self.spoken, self.language)",
     "                note = \"\""),

    ("the model answers in the project's language", ROLE,
     "language_rules(self.spoken if briefed and self.spoken else self.language,",
     "language_rules(self.language,"),

    # European Portuguese reads European Portuguese platform sentences (rows 8 to 15)
    ("a pt-PT reader is served the Brazilian sentence", VOICE,
     "    if found and _for_portugal(language, key):", "    if False:", PT_TEST),

    ("a table written in European Portuguese is rendered again", VOICE,
     '        and variant.spelled(key) != "pt-pt"', "", PT_TEST),

    ("the gerund is left as the Brazilian says it", PTPT,
     "    text = _RULES[\"gerund\"].sub(_gerund, text)\n", "", PT_TEST),

    ("what the person wrote in *italics*, backticks or links is rewritten", PTPT,
     "    for kept in _KEEP.finditer(text):", "    for kept in ():", PT_TEST),

    ("a placeholder is rewritten before it is filled", PTPT,
     r'|\*[^*\n]*\*|\{[^}]*\}")', r'|\*[^*\n]*\*")', PT_TEST),

    ("the article does not follow the new gender", PTPT,
     "        out.append(_article(article, _RULES[\"to_feminine\"]))\n    if possessive:",
     "        out.append(article)\n    if possessive:", PT_TEST),

    ("the case of the word is lost", PTPT,
     "    return new[:1].upper() + new[1:] if old[:1].isupper() else new", "    return new", PT_TEST),

    ("\"a gente\" becomes \"nós\" everywhere", PTPT,
     r'"a_gente": re.compile(r"\b(para|por|de|entre|sem)\s+a\s+gente\b", re.IGNORECASE),',
     r'"a_gente": re.compile(r"\b(para|por|de|entre|sem|)\s*a\s+gente\b", re.IGNORECASE),',
     PT_TEST),

    # which Portuguese, fixed at #1028's review (rows 16 to 20)
    ("a word Brazilians say too counts for European again", SPOKEN,
     '"""utilizador utilizadores ficheiro ficheiros equipa equipas ecrã ecrãs\n'
     '            telemóvel telemóveis autocarro',
     '"""utilizador utilizadores ficheiro ficheiros equipa equipas ecrã ecrãs\n'
     '            telemóvel telemóveis gostaria autocarro'),

    ('"a ver" counts for European again, so "tem a ver com" does', SPOKEN,
     '"progressive": ("estou", "está", "estás", "estamos", "estão"),',
     '"progressive": ("estou", "está", "estás", "estamos", "estão", "tem"),'),

    ("a phrase is looked for inside a word again", SPOKEN,
     '_PROGRESSIVE = re.compile(r" (?:"', '_PROGRESSIVE = re.compile(r"(?:"'),

    # which Portuguese, second review of #1081: no word or form Brazilians use every day
    ("pretendo and the forms of tu count for European again", SPOKEN,
     '            telemóvel telemóveis autocarro',
     '            telemóvel telemóveis pretendo tens podes queres autocarro'),

    ("the pronoun after the verb (formal Brazilian \"envie-me\") counts for European again", SPOKEN,
     "    european = len(words & _EUROPEAN) + len(_PROGRESSIVE.findall(spaced))\n",
     "    european = len(words & _EUROPEAN) + len(_PROGRESSIVE.findall(spaced))\n"
     "    european += len(re.findall(r\"\\b\\w+-(?:me|te|lhe|lhes|nos|vos)\\b\", lowered))\n"),

    ("any word after the `a` makes a progressive (\"está a caminho\")", SPOKEN,
     '+ r") a (?!par )[^\\W\\d_]*(?:ar|er|ir)(?= )")', '+ r") a [^\\W\\d_]+(?= )")'),

    ("\"estou a par\" is read as a progressive", SPOKEN,
     '+ r") a (?!par )[^\\W\\d_]*', '+ r") a [^\\W\\d_]*'),

    ("a Portuguese that names no variant ignores the conversation's", LANGUAGE,
     '    if found is not None and found != "pt":',
     '    if found is not None:'),

    ("the file a proposal writes is in the spoken language, not the project's", MODULE,
     "                    source=source, base=cfg.docs_branch, language=recorded(self.project)),",
     "                    source=source, base=cfg.docs_branch, language=lang),"),

    # A Portuguese the words do not place takes this installation's variant (rows 21 to 28)
    ("the installation's setting is never read for a plain Portuguese", SPOKEN,
     "        if portuguese in (\"pt-PT\", \"pt-BR\"):\n            return portuguese\n", "",
     VARIANT_TEST),

    ("the setting beats what the conversation last showed", SPOKEN,
     "    if found == \"pt\":\n        for earlier in (text, *before):",
     "    if found == \"pt\" and portuguese in (\"pt-PT\", \"pt-BR\"):\n        return portuguese\n"
     "    if found == \"pt\":\n        for earlier in (text, *before):", VARIANT_TEST),

    ("the environment is never read", LANGUAGE,
     "    raw = os.environ.get(PORTUGUESE_ENV, \"\").strip()", "    raw = \"\"", VARIANT_TEST),

    ("the environment beats the project's own setting", LANGUAGE,
     "    named = str(getattr(project, \"portuguese\", \"\") or \"\")\n    if named:\n        return named\n",
     "    named = \"\"\n", VARIANT_TEST),

    ("the turn forgets the installation's variant", LANGUAGE,
     "    plain = installation_portuguese(project)\n", "    plain = \"\"\n", VARIANT_TEST),

    ("a value that names no variant is accepted at load", PROJECT,
     "        named = {\"pt-pt\": \"pt-PT\", \"pt-br\": \"pt-BR\"}.get(spelled)\n        if named is None:",
     "        named = {\"pt-pt\": \"pt-PT\", \"pt-br\": \"pt-BR\"}.get(spelled, spelled)\n        if named is None:",
     VARIANT_TEST),

    ("the European rule stops naming \"registar\"", VOICE,
     "\"\\\"tela\\\"), \\\"registar\\\" (never \\\"registrar\\\"), \\\"a fazer\\\" for what is under \"",
     "\"\\\"tela\\\"), \\\"a fazer\\\" for what is under \"", VARIANT_TEST),

    ("the European rule lets the Brazilian gerund through", VOICE,
     "way, and never the Brazilian gerund (", "way, and the Brazilian form is fine (", VARIANT_TEST),

    # a word two languages spell alike decides nothing (review of the flow-v2 PR)
    ("the English list holds the Portuguese contractions again", SPOKEN,
     "        the and is are were this that", "        no do the and is are were this that", SHARED_TEST),

    ("two lexicons hold the same word again (Spanish takes \"sim\")", SPOKEN,
     "        el los las unos", "        sim el los las unos", SHARED_TEST),

    ("a lone Portuguese word in a short sentence is thin evidence again", SPOKEN,
     "    if top < 2 and (firm or len(words) > 6):", "    if top < 2 and (firm or len(words) > 3):", SHARED_TEST),

    ("the Italian list holds \"come\" and \"da\" again", SPOKEN,
     "        gli uno è erano", "        come da gli uno è erano", SHARED_TEST),

    # the European gerund converts gerunds only (review of the flow-v2 PR)
    ("a word that only ends like a gerund is read as one (the exception list)", PTPT,
     "    if word in _RULES[\"not_gerunds\"]:\n        return match.group(0)\n",
     "", GERUND_TEST),

    ("a stem with no vowel is read as a gerund's (\"lindo\" becomes \"lir\")", PTPT,
     "not in _RULES[\"short_gerunds\"] and not _RULES[\"vowel\"].search(stem):",
     "not in _RULES[\"short_gerunds\"] and False:", GERUND_TEST),

    ("the one-letter gerunds (tendo, vendo, sendo) are no longer converted", PTPT,
     "frozenset(\"tendo vendo sendo vindo dando lendo rindo\".split())", "frozenset()", GERUND_TEST),

    ("one word of another language changes a conversation's language", SPOKEN,
     "    if found is not None and read(text, firm=True) is None:\n",
     "    if False:\n", SHARED_TEST),

    # a letter two languages write decides nothing (third review of #1103)
    ("`ê` counts for French again, and \"O que você acha?\" is French", SPOKEN,
     '"fr": "œ", "de"', '"fr": "œê", "de"', SHARED_TEST),

    ("`ç` counts for French again, and \"Como faço…\" is French", SPOKEN,
     '"fr": "œ", "de"', '"fr": "œç", "de"', SHARED_TEST),

    ("`à`, which Portuguese and Italian write, counts for French again", SPOKEN,
     '"fr": "œ", "de"', '"fr": "œà", "de"', SHARED_TEST),

    ("`ü`, which Spanish writes, counts for German again", SPOKEN,
     '"de": "ß", "it"', '"de": "ßü", "it"', SHARED_TEST),

    ("an adjective that ends like a gerund is rewritten (\"está a estupender\")", PTPT,
     "vagabundo oriundo estupendo horrendo", "vagabundo oriundo", GERUND_TEST),

    ("the firm reading asks for no more evidence than the plain one", SPOKEN,
     "    if top < 2 and (firm or len(words) > 6):\n", "    if top < 2 and (len(words) > 6):\n",
     SHARED_TEST),

    # the Tech Lead's sentences read in Portugal (a needs-action conversation on our factory)
    ("the Tech Lead's catalogue serves the Brazilian entry to Portugal as it is", TECHLEAD_VOICE,
     "    if found and _for_portugal(language, key):", "    if False:", PT_TEST),

    ("the requirement's sentences lose their Portugal entry (\"aceito\" again)", TECHLEAD_VOICE,
     "Continua aceite.\"},", "Continua aceito.\"},", PT_TEST),
]
