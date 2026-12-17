"""The call of 2026-12-12, proven by breaking it — several decisions of one kind are one proposal.

THE CLAIMS, each held by `tests/test_a_batch_of_decisions_is_one_proposal.py`:

  1. **The reader keeps every marker of one kind**: a reply with a dozen `[[ESPERA: …]]` is a
     batch, and only another kind is counted as waiting.
  2. **One proposal, every card and its decision listed before the one yes**, bounded at
     `role.BATCH_LIMIT`, the rest said by name; the same card twice is staged once; a close whose
     card carries what its survivor does not is asked on its own (#567).
  3. **Each decision through its own executor**, and a failure on one card — refused, broken or
     refused by the semaphore — never loses the others; the busy one waits for the next yes; a
     batch that wrote nothing is a refusal.
  4. **The token, the page and the prompt** carry the batch.
"""

TEST = "tests/test_a_batch_of_decisions_is_one_proposal.py"

ROLE = "beeverforge/product/role.py"
ENGINE = "beeverforge/product/engine.py"
CONFIRM = "beeverforge/product/confirm.py"
STAGING = "beeverforge/product/staging.py"
VOICE = "beeverforge/product/voice.py"
ACTS = "beeverforge/product/acts.py"

MUTATIONS = [
    # ── 1. the reader ──────────────────────────────────────────────────────────────────────────
    ("the reader stages the first marker and drops the rest again", ROLE,
     "    batch = [_captured(found) for found in same] if len(same) > 1 else []",
     "    batch = []"),

    ("no act may carry several cards", ROLE,
     'BATCHED_ACTS = frozenset({"waits", "close"})',
     "BATCHED_ACTS = frozenset()"),

    ("the batch's own markers are counted as not staged", ROLE,
     "    others = [(g, f) for g, f in acts if g != act[0]] if batch else acts[1:]",
     "    others = acts[1:]"),

    # ── 2. one proposal, listed and bounded ────────────────────────────────────────────────────
    ("the bound is not kept", ENGINE,
     "        if len(items) >= BATCH_LIMIT:",
     "        if False:"),

    ("the same card twice is staged twice", ENGINE,
     '        if entry["number"] in seen:',
     "        if False:"),

    ("a close that carries what its survivor does not goes into the list", ENGINE,
     "        why = _out_of_a_batch(intent, entry, module, lang, project=project)",
     '        why = ""'),

    ("the proposal does not list the cards before the yes", VOICE,
     '    return "\\n\\n".join((words["head"].format(n=n), "\\n".join(lines), effect,',
     '    return "\\n\\n".join((words["head"].format(n=n), "", effect,'),

    # ── 3. each through its own executor; a failure never loses the others ────────────────────
    ("a refused card stops the cards after it", CONFIRM,
     "            failed.append((card, str(said)))\n",
     "            failed.append((card, str(said)))\n            break\n"),

    ("a card whose write broke stops the cards after it", CONFIRM,
     '            refusals.append("")\n            continue\n',
     '            refusals.append("")\n            break\n'),

    ("the card the semaphore refused is not staged again", CONFIRM,
     "    if busy:\n        # STAGED AGAIN FOR THE NEXT YES",
     "    if False:\n        # STAGED AGAIN FOR THE NEXT YES"),

    ("a batch that wrote nothing is said as done", CONFIRM,
     # RE-PINNED 2026-12-12: what it performed travels on the sentence
     "    if written:\n        return _with_performed(said, rows)\n    words = set(refusals)",
     "    return _with_performed(said, rows)\n    words = set(refusals)"),

    ("the batch is read whole for contention and its written cards staged again", CONFIRM,
     '    if str(performed.get("kind") or "") != "batch" and _refused_for_contention(module, '
     "before):",
     "    if _refused_for_contention(module, before):"),

    # ── 4. the token, the page, the prompt ─────────────────────────────────────────────────────
    ("the token ignores what the batch decides", STAGING,
     '    if str(entry.get("kind") or "") == "batch":\n        parts.append(f"{said[\'batch\']}',
     '    if False:\n        parts.append(f"{said[\'batch\']}'),

    ("the page is not handed the batch", ENGINE,
     "                 proposal=proposal_of(entry, project), batch=batch_of(entry, project))",
     "                 proposal=proposal_of(entry, project))"),

    ("the act's file no longer says several cards are one proposal", ACTS,
     '    return (f"SEVERAL CARDS AT ONCE',
     '    return ""\n    return (f"SEVERAL CARDS AT ONCE'),
]
