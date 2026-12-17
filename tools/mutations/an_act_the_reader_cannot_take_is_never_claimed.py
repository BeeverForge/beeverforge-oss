"""The sandbox check of 2026-12-12, proven by breaking it — an act the reply's reader cannot take
is never stripped in silence while the reply claims it.

THE CLAIMS, each held by `tests/test_an_act_the_reader_cannot_take_is_never_claimed.py`:

  1. **A notice is read in the forms a model writes it**: a `;` of its own, two lines, a trailing
     full stop, "nada", a space after `[[`; an empty one is no notice, a bare number is no card,
     and a notice left open never runs into the next marker.
  2. **The net is one place and names the act**, spelt with accents or in lower case, and never a
     wiki link: the reply says it was not done, in the person's language, one or several; the
     Tech Lead's answer too, through the same classed line; a third notice is said as not sent.
  3. **The log keeps the whole marker, bounded and scrubbed.**
"""

TEST = "tests/test_an_act_the_reader_cannot_take_is_never_claimed.py"

ROLE = "beeverforge/product/role.py"
ENGINE = "beeverforge/product/engine.py"
VOICE = "beeverforge/product/voice.py"
CONVERSATION = "beeverforge/techlead/conversation.py"

MUTATIONS = [
    # ── 1. the notice, read leniently ──────────────────────────────────────────────────────────
    ("what was seen keeps only its first `;` part", ROLE,
     '        card, said = "", parts\n', '        card, said = "", parts[:1]\n'),

    ("a card part with a full stop is not a card", ROLE,
     '    last = _unquoted(parts[-1]).rstrip(" .,!") if len(parts) > 1 else ""',
     '    last = _unquoted(parts[-1]).rstrip(" ") if len(parts) > 1 else ""'),

    ("\"nada\" is read as what was seen", ROLE,
     "    elif last.lower() in _no_card():", "    elif False:"),

    ("a bare number as the card part is cut from what was seen", ROLE,
     "    elif last.lower() in _no_card():", "    elif last.isdigit() or last.lower() in _no_card():"),

    ("a bare number is read as the notice's card", ROLE,
     "    if last and not last.isdigit() and _CARD_PART.fullmatch(last):",
     "    if last and _CARD_PART.fullmatch(last):"),

    ("a notice over two lines is not read", ROLE,
     '                        r"(?P<body>(?:(?!\\]\\]|\\[\\[)(?:[^\\n]|\\n(?!\\s*\\n)))*?)\\s*\\]\\]",',
     '                        r"(?P<body>(?:(?!\\]\\]|\\[\\[)[^\\n])*?)\\s*\\]\\]",'),

    ("a notice left open runs into the next marker", ROLE,
     '                        r"(?P<body>(?:(?!\\]\\]|\\[\\[)(?:[^\\n]|\\n(?!\\s*\\n)))*?)\\s*\\]\\]",',
     '                        r"(?P<body>(?:(?!\\]\\])(?:[^\\n]|\\n(?!\\s*\\n)))*?)\\s*\\]\\]",'),

    ("a space after the opener is no notice", ROLE,
     '_NOTICE_RE = re.compile(r"\\[\\[\\s*AVISO_OPERADORES:\\s*"',
     '_NOTICE_RE = re.compile(r"\\[\\[AVISO_OPERADORES:\\s*"'),

    ("an empty notice is taken as one", ROLE,
     "    if sum(c.isalnum() for c in seen) < _SEEN_AT_LEAST:\n        return None\n", ""),

    ("a third notice is dropped in silence", ROLE,
     "        if notice is None or len(found) >= NOTICES_PER_REPLY:\n            return match.group(0)\n",
     "        if notice is None:\n            return match.group(0)\n"
     "        if len(found) >= NOTICES_PER_REPLY:\n            return \"\"\n"),

    # ── 2. the net names the act, and the reply says it ────────────────────────────────────────
    ("a lost act is not named", ROLE,
     "    return LOST_ACT_OF.get(plain)", "    return None"),

    ("a marker spelt with an accent names no act", ROLE,
     "                    if not unicodedata.combining(c)).upper()", "                    ).upper()"),

    ("a wiki link is named as a lost act", ROLE,
     '    if not found.group("colon") and not name.isupper():\n        return None\n', ""),

    ("a capitals name without its colon names no act", ROLE,
     '    if not found.group("colon") and not name.isupper():',
     '    if not found.group("colon"):'),

    ("an act with nothing in it is taken by its reader in silence", ROLE,
     "    text, empty = _empty_acts(text)\n", "    empty = []\n"),

    ("an act with nothing in it is not said as not done", ROLE,
     "    lost_acts = list(dict.fromkeys(empty + lost_acts))\n", ""),

    ("a reply that is only a lost act is \"the harness returned nothing\"", ROLE,
     "                         or bool(notices) or bool(lost_acts) or bool(tests_of) or bool(outside),",
     "                         or bool(notices) or bool(tests_of) or bool(outside),"),

    ("the reply does not say what was not done", ENGINE,
     "    return \"\\n\\n\".join(x for x in (_not_done_said(ex, lost), *notices) if x)\n",
     "    return answer.text\n"),

    ("the line names no act", VOICE,
     "        what=words[\"and\"].join(named))\n",
     "        what=\"\")\n"),

    ("two acts not done are said as one", VOICE,
     "    return words[shape or (\"head\" if len(named) == 1 else \"heads\")].format(",
     "    return words[shape or \"head\"].format("),

    ("the Tech Lead sweeps a lost notice in silence", CONVERSATION,
     "    if lost:\n        lines.append(acts_not_done", "    if False:\n        lines.append(acts_not_done"),

    ("the Tech Lead's open notice swallows the tag after it", CONVERSATION,
     '_NOTICE_CLOSED = re.compile(r"\\[\\[\\s*AVISO_OPERADORES(?:(?!\\]\\]|\\[\\[)[^\\n]|\\n(?!\\s*\\n))*\\]\\]",',
     '_NOTICE_CLOSED = re.compile(r"\\[\\[\\s*AVISO_OPERADORES(?:(?!\\]\\])[^\\n]|\\n(?!\\s*\\n))*\\]\\]",'),

    ("the Tech Lead's lost notice is not logged with its marker", CONVERSATION,
     '            lost = said_lost(match.group(0), how=how) == "report" or lost',
     "            lost = True"),

    # ── 3. the log ─────────────────────────────────────────────────────────────────────────────
    ("the log cuts the marker short", ROLE,
     "    return said if len(said) <= _MARKER_LOGGED else said[:_MARKER_LOGGED]",
     "    return said[:120] if len(said) <= _MARKER_LOGGED else said[:_MARKER_LOGGED]"),

    ("a credential reaches the log", ROLE,
     '    said = scrub_credentials(" ".join(str(marker or "").split()))',
     '    said = " ".join(str(marker or "").split())'),

    ("the log is not bounded", ROLE,
     "    return said if len(said) <= _MARKER_LOGGED else said[:_MARKER_LOGGED]",
     "    return said if True else said[:_MARKER_LOGGED]"),
]
