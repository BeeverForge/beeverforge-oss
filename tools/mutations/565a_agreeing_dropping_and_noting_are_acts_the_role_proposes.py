"""Agreeing to a requirement, dropping it, recording a decision in it and noting a fact are acts the
role proposes from what it understood (#565, first slice), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/565a_agreeing_dropping_and_noting_are_acts_the_role_proposes.py

On a live run "pode aceitar o 66" and "sim, concordo com o requisito 66" matched no pattern, and
the model that understood both had no act to hand them to. The claims, each a row:

  1. the role's parser reads each act's marker into the gesture the engine stages it through, with
     what it carries, a quotation around the whole of it taken off and none inside it; a reply
     that is only the act is an answer; one act per reply, the first in the table's order, the
     rest counted, and a change waiting on the person outranks it; an act that did not parse is
     lost loudly;
  2. the engine stages the act through the branch the pattern reached, the role's reply in front
     of the question; a second act is said to wait, in front of a question only;
     a drop's question shows the reason that will be written;
  3. one way in: a sentence alone no longer acts, and every kind the confirmation executes is
     proposed by a marker or listed as still reached by a sentence;
  4. what the patterns guarded is written into the markers' instructions, with one act per reply,
     and the alignment that waits on an agreement says that agreement is asked first.
"""

TEST = "tests/test_the_role_proposes_what_a_requirement_needs.py"
ROLE = "beeverforge/product/role.py"
ENGINE = "beeverforge/product/engine.py"
VOICE = "beeverforge/product/voice.py"
INTENTS = "beeverforge/product/intents.py"
PINNED = "tests/test_the_conversation_is_pinned.py"
CARDS = "tests/test_card_maintenance_channel.py"
DECISION = "tests/test_a_decision_is_written_down.py"

MUTATIONS = [
    # 1. the parser
    ("TODAY'S RUN: the agreement's marker is read as nothing", ROLE,
     '    (AGREE_MARKER, _AGREE_RE, "agree", "accept"),\n', ""),
    ("a drop is staged as an acceptance", ROLE,
     '    (DROP_MARKER, _DROP_RE, "drop", "drop"),',
     '    (DROP_MARKER, _DROP_RE, "drop", "accept"),'),
    ("the quotation the person's words arrived in is written on the record", ROLE,
     "    while (len(value) >= 2 and _QUOTE_PAIRS.get(value[0]) == value[-1]",
     "    while (False and _QUOTE_PAIRS.get(value[0]) == value[-1]", CARDS),
    ("a mark inside the reason is taken for the quotation around it", ROLE,
     "           and value[0] not in value[1:-1] and value[-1] not in value[1:-1]):",
     "           ):"),
    ("any quotation mark at either end comes off, paired or not", ROLE,
     "    while (len(value) >= 2 and _QUOTE_PAIRS.get(value[0]) == value[-1]\n"
     "           and value[0] not in value[1:-1] and value[-1] not in value[1:-1]):\n"
     "        value = value[1:-1].strip()",
     "    value = value.strip(\"\".join(_QUOTE_PAIRS) + \"\".join(_QUOTE_PAIRS.values())).strip()"),
    ("a reply that is only the act is told as a harness that returned nothing", ROLE,
     # re-pinned 2026-12-11: a reply that only reopens an acceptance is an answer too (K2);
     # re-pinned 2026-12-12: …and one that only tells the operators (`notices`), or says an act
     # was not done (`lost_acts`)
     # re-pinned 2026-12-14: …and one that only puts cards in the queue (`starts`)
     "    return ProductAnswer(ok=bool(text) or act is not None or starts or bool(reopen)\n",
     "    return ProductAnswer(ok=bool(text) or bool(reopen) or bool(notices)\n"),
    ("a second act in one reply is staged over the first", ROLE,
     "    act = None if (adjusted or accepted) or not acts else acts[0]",
     "    act = None if (adjusted or accepted) or not acts else acts[-1]"),
    ("the acts a reply carried past the first are not counted", ROLE,
     # RE-PINNED 2026-12-12: the count is of the acts of another kind than a batch's
     # RE-PINNED 2026-12-14: and a start of the agreed work beside another act is one of them
     "                         acts_not_staged=(len(others) + (starts and not beside)) if act else 0,",
     "                         acts_not_staged=0,"),
    ("an act on a requirement is read beside a change waiting on the person", ROLE,
     "    act = None if (adjusted or accepted) or not acts else acts[0]",
     "    act = None if not acts else acts[0]"),
    # RE-PINNED 2026-12-12: the net is one place (`role._sweep`), for a marker balanced or left
    # open alike — one row, which the tests of both shapes hold
    ("an act that did not parse is dropped in silence", ROLE,
     # re-pinned 2026-12-12: the act is read in `lost_act`, the one place both roles name it
     "    return LOST_ACT_OF.get(plain)", "    return None"),
    # RETIRED 2026-12-12: "an act left open is dropped in silence" — the open marker goes through
    # the same line of `_sweep` as the balanced one, which the row above cuts

    # 2. the engine
    ("the engine ignores an act the role proposed", ENGINE,
     '    intent = GESTURE_INTENT.get(getattr(answer, "gesture", ""))',
     "    intent = None"),
    ("the act is staged without what its marker carried", ENGINE,
     '                               {**(getattr(answer, "gesture_args", None) or {}),\n',
     "                               {\n"),
    ("the role's reply is dropped from in front of the question", ENGINE,
     '                                "preamble": f"{answer.text}\\n\\n" if answer.text else "",\n'
     '                                "later": later},',
     '                                "preamble": "",\n'
     '                                "later": later},'),
    # re-pinned 2026-12-14: what is left out is named, with why (`engine._later`)
    ("a second act is left unstaged without a word to the person", ENGINE,
     '    return f"{said}\\n\\n" if said else ""\n',
     '    return ""\n'),
    ("the second act is said to wait where nothing was staged", ENGINE,
     '                                "preamble": f"{answer.text}\\n\\n" if answer.text else "",\n'
     '                                "later": later},',
     '                                "preamble": (f"{answer.text}\\n\\n" if answer.text else "")'
     ' + later,\n'
     '                                "later": ""},'),
    ("the second act's wait is never said", ENGINE,
     '    asking = preamble + captures.get("later", "")',
     "    asking = preamble"),
    # A REFUSAL IS SAID WITHOUT THE REPLY since 2026-12-13
    # (`the_reply_never_claims_an_act_the_platform_did_not_do.py`), and without the role's name
    ("a requirement the base does not have is said behind the role's name", ENGINE,
     '                                                   "" if preamble else name, lang)\n'
     "        if instead:\n            return undone(preamble, instead)\n        if req.is_promise:",
     "                                                   name, lang)\n"
     "        if instead:\n            return undone(preamble, instead)\n        if req.is_promise:",
     PINNED),
    ("a drop's question hides the reason that will be written", ENGINE,
     "                                was_a_promise=was_a_promise, reason=reason, language=lang)",
     "                                was_a_promise=was_a_promise, language=lang)"),
    ("the reason is left out of the drop's question", VOICE,
     "    if not reason.strip():\n        return text\n",
     "    if True:\n        return text\n"),

    # 3. one way in
    ("the sentence that read an acceptance comes back beside the marker", INTENTS,
     "    # RETIRED 2026-10-10 (#565): `accept`, `decision` and `drop` are acts the role proposes —\n",
     '    ("accept", re.compile(_NOT_NEGATED + r"\\b(?:aceit[ae])\\b[^\\d]{0,40}"\n'
     '                          + _requirement("number"), re.IGNORECASE)),\n'
     "    # RETIRED 2026-10-10 (#565): `accept`, `decision` and `drop` are acts the role proposes —\n"),
    ("a kind the confirmation executes is neither proposed nor listed", ROLE,
     '    (FACT_MARKER, _FACT_RE, "fact", "fact"),\n', ""),

    # 4. what the patterns guarded
    ("the decision's instruction stops ruling out one still being discussed", "beeverforge/product/acts.py",
     '"them (that is [[DECISAO: …]]), nor for one still being discussed.\\n\\n"',
     '"them (that is [[DECISAO: …]]).\\n\\n"', DECISION),
    # re-pinned 2026-12-14: the rule is a marker for EVERY act asked for, never one at a time
    ("the prompt stops asking for a marker for every act", "beeverforge/product/acts.py",
     ' EVERY ACT THEY ASKED FOR has its "\n'
     '            "marker, all in one reply: the platform stages what one proposal holds and names'
     ' the "\n'
     '            "rest — never say you can do one thing at a time.\\n\\n"',
     '\\n\\n"'),
    ("the alignment sends the person on before the agreement is answered", VOICE,
     # RE-PINNED 2026-10-11 (#565 slice b): the alignment is proposed too, so the sentence asks to
     # be asked for it instead of quoting one
     "está acordado e confirme quando eu perguntar; depois, me peça para alinhar",
     "está acordado, e depois me peça para alinhar", CARDS),
]
