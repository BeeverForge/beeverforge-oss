"""What a person dictates is recorded whole, or refused before it is asked (#995).

Run:  .venv/bin/python tools/mutate.py tools/mutations/995_what_a_person_dictates_is_never_cut_without_notice.py

The claims: a decision, the reason of a drop or of a close and the text of a card's correction are
recorded WHOLE up to `engine.DICTATED_LIMIT` (4000) and refused above it, before any confirmation,
in a sentence that says the limit and the length; the register's cell no longer cuts, and the
`[[CORRIGIR]]` marker no longer loses its text over 2000.

Rows 1-2 are the bound itself (its value and its edge). Rows 3-6 put the old cut back on each of the
four texts; rows 7-10 remove each refusal, so a text over the bound is asked about again. Row 11
puts the register cell's cut back, row 12 the marker's cap, rows 13-14 drop the limit and the
length from the person's sentence.
"""

TEST = "tests/test_what_a_person_dictates_is_never_cut_without_notice.py"
#: the close and the correction are proven by the other test of this branch
OTHER = "tests/test_a_correction_the_platform_will_refuse_is_never_asked_to_be_confirmed.py"

ENGINE = "beeverforge/product/engine.py"
AUTHORING = "beeverforge/product/authoring.py"
VOICE = "beeverforge/product/voice.py"

MUTATIONS = [
    ("the bound is shorter than the texts the platform promises to record", ENGINE,
     "DICTATED_LIMIT = 4000", "DICTATED_LIMIT = 1000"),

    ("a text of exactly the limit is refused", ENGINE,
     "        if len(decision) > DICTATED_LIMIT:", "        if len(decision) >= DICTATED_LIMIT:"),

    ("THE DEFECT: a decision is cut at 400 before it is shown", ENGINE,
     '        decision = (captures.get("decision") or "").strip().rstrip(".")\n',
     '        decision = (captures.get("decision") or "").strip().rstrip(".")[:400]\n'),

    ("a drop's reason is cut at 300 before it is shown", ENGINE,
     '        reason = (captures.get("reason") or "").strip()\n'
     '        if len(reason) > DICTATED_LIMIT:',
     '        reason = (captures.get("reason") or "").strip()[:300]\n'
     '        if len(reason) > DICTATED_LIMIT:'),

    # RE-PINNED 2026-12-12: a close's entry is read in `engine._close_entry`
    ("a close's reason is cut at 300 before it is shown", ENGINE,
     '    reason = (captures.get("reason") or "").strip()\n    if not number:',
     '    reason = (captures.get("reason") or "").strip()[:300]\n'
     '    if not number:', OTHER),

    ("a correction's text is cut at 2000 before it is shown", ENGINE,
     '        text = (captures.get("text") or "").strip()\n        new_title',
     '        text = (captures.get("text") or "").strip()[:2000]\n        new_title', OTHER),

    ("a decision over the bound is asked about", ENGINE,
     "        if len(decision) > DICTATED_LIMIT:", "        if False:"),

    ("a drop's reason over the bound is asked about", ENGINE,
     '        reason = (captures.get("reason") or "").strip()\n'
     '        if len(reason) > DICTATED_LIMIT:',
     '        reason = (captures.get("reason") or "").strip()\n        if False:'),

    ("a close's reason over the bound is asked about", ENGINE,
     '    if not number:\n        return None, ""\n    if len(reason) > DICTATED_LIMIT:',
     '    if not number:\n        return None, ""\n    if False:', OTHER),

    ("a correction's text over the bound is asked about", ENGINE,
     "        if len(text) > DICTATED_LIMIT:", "        if False:", OTHER),

    ("the register's cell cuts what was dictated", AUTHORING,
     '    return (value or "").translate(_CELL_UNSAFE).strip() or _w(language, "undeclared")',
     '    return (value or "").translate(_CELL_UNSAFE).strip()[:400] or '
     '_w(language, "undeclared")'),

    ("the correction marker loses its text over 2000 characters", "beeverforge/product/role.py",
     "(?:(?!\\]\\])[\\s\\S]){{3,}})\\]\\]", "(?:(?!\\]\\])[\\s\\S]){{3,2000}})\\]\\]", OTHER),

    ("the refusal does not say the limit (Portuguese)", VOICE,
     '"esse texto tem {length} caracteres e o que posso registrar tem no "\n'
     '                               "máximo {limit}, então',
     '"esse texto tem {length} caracteres e o que posso registrar tem no "\n'
     '                               "máximo, então'),

    ("the refusal does not say the length (English)", VOICE,
     '"that text is {length} characters long and what I can record is "',
     '"that text is too long and what I can record is "'),
]
