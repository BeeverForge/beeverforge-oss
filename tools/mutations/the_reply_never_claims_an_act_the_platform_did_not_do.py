"""The sandbox check of 2026-12-13, proven by breaking it — the role's reply claimed an act ("your yes
is the acceptance of that delivery") and the platform's refusal of it stood under the claim.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/the_reply_never_claims_an_act_the_platform_did_not_do.py

THE CLAIMS, each held by `tests/test_the_reply_never_claims_an_act_the_platform_did_not_do.py`:

  1. **A claim of an act not done is never said**, for every act: refused before its yes, come to
     nothing, or written so no reader could take it. The role writes the reply again, once.
  2. **The second reply is read like the first**, under the platform's own sentence; one that
     claims it again, or did not come, is not said; what needs a draft is not drafted twice.
  3. **Nothing is lost and nothing is said twice**: a question nobody read is not recorded, the
     operators are told once, a plan is recorded before the draft of its item, and the role's own
     notes keep the reply they belong to.
  4. **The role is told the rule**: what was not done, why, what it had asked this person last —
     and, in its prompt, that a bare yes answers what it asked last.
"""

TEST = "tests/test_the_reply_never_claims_an_act_the_platform_did_not_do.py"

ENGINE = "beeverforge/product/engine.py"
ACTS = "beeverforge/product/acts.py"
LAST = "beeverforge/product/last_asked.py"
VOICE = "beeverforge/product/voice.py"

MUTATIONS = [
    # ── 1. the claim goes ──────────────────────────────────────────────────────────────────────
    ("the refusal is said under the reply that claimed the act", ENGINE,
     "    if isinstance(offered, Undone) and (answer.text or \"\").strip():\n", "    if False:\n"),

    ("the platform's sentence brings the claim back with it", ENGINE,
     "        why = _sentence(offered.alone)\n", "        why = _sentence(offered)\n"),

    ("a refusal carries no sentence of its own", ENGINE,
     "    said.alone = sentence\n", "    said.alone = str(said)\n"),

    ("an act that came to nothing is claimed in silence", ENGINE,
     "    if offered is None and announced:\n", "    if False:\n"),

    ("an act refused for who asked it keeps its claim", ENGINE,
     "        return undone(preamble, unauthorized_message(project), name=name)\n",
     "        return f\"{preamble}{unauthorized_message(project)}\"\n"),

    ("a lost act's claim stands over its line", ENGINE,
     "            return _with_a_lost_act(ex, again or answer)\n",
     "            _say_what_was_not_done(ex, answer)\n            return _acted(ex, answer)\n"),

    ("the line about a dropped claim points above it", VOICE,
     "    return words[shape or (\"head\" if len(named) == 1 else \"heads\")].format(",
     "    return words[\"head\" if len(named) == 1 else \"heads\"].format("),

    # ── 2. the reply written again ─────────────────────────────────────────────────────────────
    ("the role is never asked to say it again", ENGINE,
     "        again = None if asked_again else _said_again(ex, answer, why)\n",
     "        again = None\n"),

    ("the second reply hides what was not done", ENGINE,
     '            return _joined(_acted(ex, again, asked_again=True, before=why),\n',
     '            return _joined(_acted(ex, again, asked_again=True),\n'),

    ("a reply that claims it again is said", ENGINE,
     '        return "\\n\\n".join(dict.fromkeys(x for x in (before, why, *notices, *withdrawn) if x))\n',
     '        return "\\n\\n".join([answer.text, why])\n'),

    ("a lost act gets no second chance", ENGINE,
     "        again = _said_again(ex, answer, _not_done_said(ex, lost))\n", "        again = None\n"),

    ("a draft that came to nothing is drafted again", ENGINE,
     "                _announced(again) in _DRAFTED_FIRST and _announced(again) == _announced(answer)):",
     "                False):"),

    ("a role that fails the second time costs the platform's sentence", ENGINE,
     "    except Exception:  # noqa: BLE001 — the platform's sentence is said alone\n",
     "    except KeyError:\n"),

    # ── 3. nothing lost, nothing twice ─────────────────────────────────────────────────────────
    ("a question in a reply nobody read is recorded", ENGINE,
     # RE-PINNED 2026-12-14: what an earlier notice says is taken back in between
     "    withdrawn = [*_withdraw_what_the_merge_overtook(ex), *_withdraw_what_moved(ex)]\n",
     "    _record_the_decisions(ex, answer)\n"
     "    withdrawn = [*_withdraw_what_the_merge_overtook(ex), *_withdraw_what_moved(ex)]\n"),

    ("the operators are told again by the second reply", ENGINE,
     "                again.notices, again.tests_of, again.outside = [], [], []\n",
     "                again.tests_of, again.outside = [], []\n"),

    ("the plan is recorded after the draft of its item", ENGINE,
     "    _record_the_plan(ex.project, ex.thread, ex.user, answer)\n", ""),

    ("a note of the role's own costs the person the answer", ENGINE,
     "_ITS_OWN_NOTES = frozenset({\"plan\", \"decision\"})\n", "_ITS_OWN_NOTES = frozenset()\n"),

    # ── 4. what the role is told ───────────────────────────────────────────────────────────────
    ("the role is not told why", ENGINE,
     # RE-PINNED 2026-12-14: a caller may hand a note of its own
     "    note = note or _NOT_DONE_NOTE.format(said=said, why=why, asked=_asked_last(ex))\n",
     "    note = note or _NOT_DONE_NOTE.format(said=said, why=\"\", asked=_asked_last(ex))\n"),

    ("the role is not told what it had asked last", ENGINE,
     "    note = note or _NOT_DONE_NOTE.format(said=said, why=why, asked=_asked_last(ex))\n",
     "    note = note or _NOT_DONE_NOTE.format(said=said, why=why, asked=\"\")\n"),

    ("the last line is read without its words", LAST,
     "                 text=str(extra.get(\"text\") or \"\"))\n", "                 text=\"\")\n"),

    ("the grammar says nothing of a bare yes", ACTS,
     "        \"suggestion of yours. A BARE YES answers what you asked LAST. EVERY ACT",
     "        \"suggestion of yours. EVERY ACT"),

    ("the acceptance's procedure says nothing of a bare yes", ACTS,
     "version they tried in its preview. A BARE YES, \\\"it works\\\" included, answers what \"\n"
     "            \"you asked LAST: when", "version they tried in its preview. When"),

    ("the agreement's procedure says nothing of a bare yes", ACTS,
     "            \"bare yes answers what you asked LAST, and agrees to nothing else. NOT \"\n",
     "            \"bare yes is not one. NOT \"\n"),
]
