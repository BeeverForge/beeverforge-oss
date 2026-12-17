"""The sandbox check of 2026-12-13, proven by breaking it — three answers given in a requirement's own
conversation left its three questions open, and an agreement was then offered and refused.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/an_open_question_is_closed_wherever_it_is_answered.py

THE CLAIMS, each held by `tests/test_an_open_question_is_closed_wherever_it_is_answered.py`:

  1. **What is open is the requirement's document**, whichever conversation the answer is given in,
     and whichever door records it: a yes, the form's row, a card. The needs-action conversation
     follows, and a requirement with nothing open costs no model call.
  2. **No agreement is offered that the yes would refuse**: not when the person says it is agreed,
     not by the yes that writes the requirement; each open question is named instead, and the rule
     asked before is the one the acceptance applies.
  3. **The role is told both.**
"""

TEST = "tests/test_an_open_question_is_closed_wherever_it_is_answered.py"

SESSIONS = "beeverforge/product/action_sessions.py"
CONFIRM = "beeverforge/product/confirm.py"
ENGINE = "beeverforge/product/engine.py"
MODULE = "beeverforge/product/module.py"
CATALOG = "beeverforge/actions/catalog.py"
ASKS = "beeverforge/runtime/temporal/asks.py"
VOICE = "beeverforge/product/voice.py"
ACTS = "beeverforge/product/acts.py"

MUTATIONS = [
    # ── 1. closed wherever it is answered ──────────────────────────────────────────────────────
    ("a decision of a conversation closes no question", CONFIRM,
     "    settles, spoken = action_sessions.settles_of(project, module, entry[\"number\"],\n"
     "                                                 entry.get(\"decision\", \"\"), language=lang)\n",
     "    settles, spoken = [], {}\n"),

    ("only a requirement with a needs-action conversation has questions", SESSIONS,
     "        if not questions:\n            return [], {}\n        settled, spoken",
     "        if not questions or _gate_session(project, number) is None:\n            return [], {}\n"
     "        settled, spoken"),

    ("a requirement with nothing open costs a model call", SESSIONS,
     "        if not questions:\n            return [], {}\n        settled, spoken",
     "        settled, spoken"),

    ("a document that cannot be read costs the decision", SESSIONS,
     "    except Exception as exc:  # noqa: BLE001 — said; the decision is still recorded\n",
     "    except KeyError as exc:\n"),

    ("what is left is said only where a conversation asks it", SESSIONS,
     "    if item is None:\n        return said\n", "    if item is None:\n        return \"\"\n"),

    ("the needs-action conversation goes on asking", SESSIONS,
     "    item = _gate_session(project, number)\n    if item is None:\n        return said\n",
     "    return said\n"),

    ("the form's row records the answer and leaves the question", CATALOG,
     "                proj, by.id, via=getattr(module, \"_via\", \"api\")) else ([], {})\n",
     "                proj, by.id, via=getattr(module, \"_via\", \"api\")) and False else ([], {})\n"),

    ("somebody who may not decide spends a model call", CATALOG,
     "            proj, module, num, said, language=lang) if may_act(\n"
     "                proj, by.id, via=getattr(module, \"_via\", \"api\")) else ([], {})\n",
     "            proj, module, num, said, language=lang)\n"),

    ("the form's row leaves the needs-action conversation as it was", CATALOG,
     "                                                  by=by.id) if settles and result.ok else \"\")\n",
     "                                                  by=by.id) if False else \"\")\n"),

    ("an answer written on a card leaves the question", ASKS,
     "    number, ask, spoken = int(requirement), settles is None, {}\n",
     "    number, ask, spoken = int(requirement), False, {}\n"),

    ("an answer written on a card leaves the needs-action conversation as it was", ASKS,
     "    if ask and settles and result.ok:\n", "    if False:\n"),

    ("the answer whose own call named its questions is asked about again", ASKS,
     "    number, ask, spoken = int(requirement), settles is None, {}\n",
     "    number, ask, spoken = int(requirement), True, {}\n"),

    ("the same words, now closing a question, are already recorded", MODULE,
     "                text=_as_decided(number, decision, settles), seen=seen,\n",
     "                text=_as_decided(number, decision), seen=seen,\n"),

    # ── 2. no agreement that would be refused ──────────────────────────────────────────────────
    ("the agreement is put to the person over open questions", ENGINE,
     "        if held:\n            return said(held)\n", ""),

    ("the first yes stages the second over the questions it wrote", CONFIRM,
     "                                         [] if held else cards, code_less and not held, lang)\n",
     "                                         cards, code_less, lang)\n"),

    ("the opened card still asks for the agreement", VOICE,
     "    said = _pick(_CARDS_OPENED_HELD if held else _CARDS_OPENED_AWAITING, language).format(",
     "    said = _pick(_CARDS_OPENED_AWAITING, language).format("),

    ("a product before its code still asks for the agreement", VOICE,
     "    if held:\n        return f\"{_pick(_WRITTEN_BEFORE_CODE_HELD, language)}\\n\\n{held}\"\n", ""),

    ("only the number of open questions is said", VOICE,
     "                       items=\"\\n\".join(f\"• {q}\" for q in questions))\n",
     "                       items=\"\")\n"),

    ("whoever did not ask is offered the yes that is refused them", MODULE,
     "        if refused and may_act(self.project, actor, via=self._via):\n"
     "            return WriteResult(ok=False, refusal=NOT_YOURS, detail=refused)\n"
     "        # THE GATE GATES", "        # THE GATE GATES"),

    ("a person whose admins' yes will answer is told they may not", MODULE,
     "        if refused and may_act(self.project, actor, via=self._via):\n", "        if refused:\n"),

    ("the acceptance no longer applies the rule the offer asked", MODULE,
     "        held = self._held_back(req, actor=actor, force=force)\n        if held is not None:\n"
     "            return held\n", ""),

    ("a check that fails costs the requirement just written its sentence", SESSIONS,
     "    except Exception as exc:  # noqa: BLE001 — the yes refuses it, in its own words\n",
     "    except KeyError as exc:\n"),

    # ── 3. what the role is told ───────────────────────────────────────────────────────────────
    ("the role agrees to a requirement with questions open", ACTS,
     '            "its preview (that is [[ACEITE: #N]]). A REQUIREMENT WITH OPEN QUESTIONS is not agreed "\n            "yet: never offer its agreement; say how many are open — the index has the count — and "\n',
     '            "its preview (that is [[ACEITE: #N]]). Say how many questions are open — and "\n'),
]
