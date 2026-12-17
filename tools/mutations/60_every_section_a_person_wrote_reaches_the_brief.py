"""#60, proven by breaking it — every section a person wrote on a card reaches the job's brief."""

TEST = "tests/test_every_section_a_person_wrote_reaches_the_brief.py"

MUTATIONS = [
    ('a section the parser has no name for is dropped from the carried text', 'beeverforge/adapters/tracker/parse.py',
     '        if key is None or key in seen:\n            if text:',
     '        if False:\n            if text:'),

    ('prose under a Scope heading that is no bullet is dropped', 'beeverforge/adapters/tracker/parse.py',
     '            prose = "\\n".join(_read_list(text)[1]).strip()',
     '            prose = ""'),

    ('a named section is carried again beside its field', 'beeverforge/adapters/tracker/parse.py',
     '        elif key in ("in scope", "out of scope"):',
     '        elif key:\n            out.append((written, text))\n        elif key in ("in scope", "out of scope"):'),

    ('the carried text is rendered outside the fence', 'beeverforge/adapters/agent/base.py',
     '"hold"] + _fenced(nonce, *also)',
     '"hold"] + also'),
    ('a card with nothing unnamed still gets a carried section', 'beeverforge/adapters/agent/base.py',
     '    if also := _also_written(t):',
     '    if also := ["## x\\ny"]:'),

    ('the carried text is left out of the fence marker draw', 'beeverforge/adapters/agent/base.py',
     # RE-PINNED 2026-12-10: the draw also reads the product's lent text (builder-has-the-product)
     '                                           *_also_written(t), *lent)\n',
     '                                           *lent)\n'),

    ('a repeat of a named section is dropped: only its first fills the field', 'beeverforge/adapters/tracker/parse.py',
     '        if key is None or key in seen:\n            if text:',
     '        if key is None:\n            if text:'),

    ('a heading with nothing under it is carried as an empty section', 'beeverforge/adapters/tracker/parse.py',
     '        if key is None or key in seen:\n            if text:',
     '        if key is None or key in seen:\n            if True:'),

    ('the parent block of a split child is carried a second time', 'beeverforge/adapters/tracker/parse.py',
     '        if norm.startswith(carried):\n            continue\n',
     ''),

    ('the text above the first heading is dropped', 'beeverforge/adapters/tracker/parse.py',
     '    if preamble:\n        out.append(("", preamble))\n',
     ''),
]
