"""A word or a letter another language writes is no evidence of a language (review of #1081).

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/a_word_another_language_writes_is_no_evidence.py

Rows 1 and 2 are the count: the score reads the claims as the rows hold them again, words then
letters. Rows 3 to 5 are what a language writes: its everyday words left out, the spelling without
accents left out, and a claim counted whoever else writes it. Rows 6 and 7 are the letters: one
another language writes counts, and only the letters of the claims row are known. Rows 8 to 12 take
one entry out of a table: `das`, `for` and `der` are no longer said to be Portuguese, `per` no
longer English, and `ç` no longer a letter Portuguese writes. Row 13 is the review's own: `no` is
claimed by English again. It no longer votes, and the test that names the claims that count for
nobody sees it.
"""

TEST = "tests/test_a_word_another_language_writes_is_no_evidence.py"

SPOKEN = "beeverforge/language/spoken.py"

MUTATIONS = [
    ("the words are counted as the rows claim them, whoever else writes them", SPOKEN,
     "for code, counted in _COUNTED.items()}", "for code, counted in _LEXICON.items()}"),

    ("the letters are counted as the row claims them", SPOKEN,
     "    for code, letters in _MARKS.items():", "    for code, letters in _LETTERS.items():"),

    ("a language writes only what it claims, not its everyday words", SPOKEN,
     "    writes = {code: _LEXICON[code] | _EVERYDAY[code] for code in _LEXICON}",
     "    writes = {code: _LEXICON[code] for code in _LEXICON}"),

    ("the spelling without accents is not something a language writes", SPOKEN,
     "    typed = {code: words | {_bare(word) for word in words} "
     "for code, words in writes.items()}",
     "    typed = dict(writes)"),

    ("a claim counts whoever else writes it", SPOKEN,
     "        counted[code] = frozenset(word for word in _LEXICON[code] if word not in taken)",
     "        counted[code] = frozenset(_LEXICON[code])"),

    ("a letter another language writes counts", SPOKEN,
     "        marks[code] = \"\".join(sorted(spelt[code] - "
     "set().union(*(spelt[o] for o in others))))",
     "        marks[code] = \"\".join(sorted(spelt[code]))"),

    ("only the letters of the claims row are known, not every letter of the spelling", SPOKEN,
     "    spelt = {code: set(_LETTERS[code]) | set(_ACCENTS[code]) for code in _LEXICON}",
     "    spelt = {code: set(_LETTERS[code]) for code in _LEXICON}"),

    ("`das` is not said to be Portuguese, so it is German again", SPOKEN,
     "        a o as os um uma uns umas de do da dos das em no na",
     "        a o as os um uma uns umas de do da dos em no na"),

    ("`for` is not said to be Portuguese, so it is English again", SPOKEN,
     "ser sendo sido for forem fosse", "ser sendo sido forem fosse"),

    ("`der` is not said to be Portuguese, so it is German again", SPOKEN,
     "dá dar deu der vem vir vier", "dá dar deu vem vir vier"),

    ("`per` is not said to be English, so it is Italian again", SPOKEN,
     "against per not no yes also", "against not no yes also"),

    ("`ç` is not a letter Portuguese writes, so it is French", SPOKEN,
     '"pt": "áâãàçéêíóôõú"', '"pt": "áâãàéêíóôõú"'),

    ("`no` is claimed by English again", SPOKEN,
     "        then than but if yes need want like make",
     "        then than but if yes no need want like make"),
]
