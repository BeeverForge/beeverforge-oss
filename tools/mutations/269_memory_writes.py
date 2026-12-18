"""#269 slice 3 (memory writes: "done before?" over the whole memory, the visibility of documents in
every path into a client's turn, the distillation of a quiet conversation, and a yes that is never
lost to contention), proven by breaking it.

FOUR CLAIMS, each cut here and each required to go red:

  1. **"Was this done before?" reads the whole memory.** The module hands `already_asked` what the
     product's index found — dropped and superseded requirements, closed cards of any age,
     documents, distillates — each held to the same word overlap, cited with what became of it,
     searched in the turn's scope, recorded, never under the semaphore; and the draft is checked
     against the same section.
  2. **An internal document never reaches a client's turn.** The view a turn reads is made to its
     audience: nothing labelled internal or labelled by nobody, no other conversation's direct
     distillate, no folder of only those, the curated truth kept; decided before the view is made,
     never falling back to the shared directory, and said in the manifest by a count. The index
     keeps a distillate's conversation and sends a direct one back only to it.
  3. **A quiet conversation is distilled once per span, through the semaphore, naming nobody.**
     Only when quiet, bounded, after what was distilled, from its addressed lines by role; the
     model outside the lock and the write under it, re-checked in the base; everybody the product
     knows, every address and mention withheld; labelled for its conversation's reader; never read
     again nor announced by the documents' pass; on the knowledge tick, registered.
  4. **Saved when confirmed.** Every kind a person says yes to writes in the confirmation; a yes the
     semaphore refused wrote nothing and is staged again, and only then.

The guards under test: `tests/test_the_memory_writes.py` (the default), and the rows that name
another file.
"""

TEST = "tests/test_the_memory_writes.py"
TICK = "tests/test_the_documents_are_read_on_the_schedule_and_on_an_event.py"

ASKED = "beeverforge/product/asked.py"
MODULE = "beeverforge/product/module.py"
ROLE = "beeverforge/product/role.py"
RETRIEVAL = "beeverforge/product/index/retrieval.py"
SEARCH = "beeverforge/product/index/search.py"
ITEMS = "beeverforge/product/index/items.py"
RECORD = "beeverforge/product/documents/record.py"
INGEST = "beeverforge/product/documents/ingest.py"
WORKSPACE = "beeverforge/product/workspace.py"
DISTIL = "beeverforge/product/distil.py"
AUTHORING = "beeverforge/product/authoring.py"
CONFIRM = "beeverforge/product/confirm.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
WORKER = "beeverforge/runtime/temporal/worker.py"

def _only(name: str) -> str:
    """One test of the default file: a row that names it is cut against that test alone."""
    return f"{TEST}::{name}"


MUTATIONS = [
    # ── 1. "was this done before?" reads the whole memory ─────────────────────────────────────
    ("the module hands the index's hits to nothing", MODULE,
     "                                      found=_done_before(self, text))",
     "                                      found=())"),

    ("the done-before search reads the requirements alone", RETRIEVAL,
     "DONE_BEFORE_KINDS = (REQUIREMENT, DECISION, CARD, DOCUMENT, DISTILLATE)",
     "DONE_BEFORE_KINDS = (REQUIREMENT,)"),

    ("a closed card the index found is not a lead", ASKED,
     "    if kind == \"card\":",
     "    if False:"),

    ("a dropped requirement is not said to be dropped", ASKED,
     "_STANDING = {\"superseded\": \"superseded\", \"dropped\": \"dropped\", "
     "\"unreadable\": \"could not be read\"}",
     "_STANDING = {\"superseded\": \"superseded\", \"unreadable\": \"could not be read\"}"),

    ("what a live requirement replaced is never read", ASKED,
     "        yield from getattr(hit, \"history\", None) or ()",
     "        yield from ()"),

    ("a superseded requirement is not said to be superseded by what replaced it", ASKED,
     "        said = \"superseded by \" + \", \".join(f\"REQ-{int(n):04d}\" for n in successors)",
     "        said = \"\""),

    ("an index hit is a lead whatever it shares with the request", ASKED,
     "    if not _plausible(shared, score):\n        return None\n    date = ",
     "    if False:\n        return None\n    date = ",
     _only("test_an_index_hit_that_shares_one_word_with_the_request_is_not_a_lead")),

    ("a distilled conversation is not a lead", ASKED,
     "    if kind == \"distillate\":",
     "    if False:"),

    ("a document is not a lead", ASKED,
     "    if kind == \"document\":",
     "    if False:"),

    # RETIRED 2026-09-25: "the done-before search of a pack another conversation may read is the turn's own" — the product owner decided that whoever talks to the
    # product role reads everything the product exposes (replacing #266 decision 8 for what
    # the role reads); the withholding this row cut is gone, and
    # 336b_everybody_reads_everything.py guards the rule that replaced it.

    ("the done-before search tries under the semaphore", MODULE,
     "        if semaphore.held_here(project):\n            return []\n"
     "        audience, conversation, own = _the_search_scope(module, getattr(module, "
     "\"_combined\", None))",
     "        audience, conversation, own = _the_search_scope(module, getattr(module, "
     "\"_combined\", None))"),

    ("the done-before search is recorded as the engine's", RETRIEVAL,
     "    return run(project, query, by=DONE_BEFORE, conversation=conversation)",
     "    return run(project, query, by=ENGINE, conversation=conversation)"),

    ("the draft is not checked against what the answer was shown", MODULE,
     "        section = self.already_asked(request) if _takes(role.draft, \"asked\") else \"\"",
     "        section = \"\""),

    ("the draft is not told to report a dropped twin as a duplicate", ROLE,
     # RE-PINNED 2026-10-12 (#661): the instruction goes on to the conversation it is written from
     "               \"that cites it by its reference and says what became of it.\" if asked "
     "else \"\")",
     "               \"that cites it by its reference and says what became of it.\" if False "
     "else \"\")"),

    # ── 2. an internal document never reaches a client's turn ─────────────────────────────────
    ("the view is made with nothing withheld", MODULE,
     "            made = turn_view(turns, docs=docs, sources=sources, withheld=withheld)",
     "            made = turn_view(turns, docs=docs, sources=sources, withheld=())",
     _only("test_a_view_holds_no_other_conversation_s_direct_distillate")),

    ("a document nobody labelled is shown to a client's view", RECORD,
     "        if not may_read(label, reader):\n            out.append(path)",
     "        if not may_read(label, reader) and _from != \"default\":\n            "
     "out.append(path)"),

    ("a document's own front matter is not read for the view", RECORD,
     "        label, _from, _notes = audience(path, \"\" if link else declared(root, path))",
     "        label, _from, _notes = audience(path, \"\")"),

    ("another conversation's direct distillate is in the view", RECORD,
     "        if distilled is not None and distilled[0] and distilled[1] != mine:",
     "        if False:"),

    ("the curated truth is withheld from a client's view", RECORD,
     "        if curated is not None and curated(path):\n            continue\n",
     ""),

    ("a folder holding only what is withheld is made anyway", WORKSPACE,
     "            if rel in files or (rel in folders and rel not in kept_dirs):",
     "            if rel in files:"),

    # RE-PINNED 2026-12-14 (#1460): no view that cannot be made falls back to the shared one now,
    # withheld documents or not; the cut is the fallback itself
    ("a view that cannot be made to its audience falls back to the shared one", MODULE,
     "            return self._an_empty_view(turns, \"the view could not be made\", len(withheld))",
     "            return shared if shared is not None else str(docs)"),

    ("a view whose documents could not be judged hands over everything", MODULE,
     "        if withheld is None:\n            return self._an_empty_view(",
     "        if False:\n            return self._an_empty_view("),

    # RETIRED 2026-11-29: "the audience is decided after the view is made" — since the product
    # owner's decision of 2026-09-25 `turn_audience` answers INTERNAL for every turn, so the view
    # is the same whether the audience is set before or after it, and nothing in production can
    # see the order. The code keeps setting it first, the order the view needs if a turn's
    # audience is ever narrowed again; 336b_everybody_reads_everything.py guards today's rule.

    # RETIRED 2026-09-25: "a view made before the answer is the widest" — the product owner decided that whoever talks to the
    # product role reads everything the product exposes (replacing #266 decision 8 for what
    # the role reads); the withholding this row cut is gone, and
    # 336b_everybody_reads_everything.py guards the rule that replaced it.

    # re-pinned 2026-11-22: the knowledge source's gaps (ADR-0052 D15) joined the list before it
    ("the manifest does not say what the view left out", MODULE,
     "                                 gaps=[*gaps, *found_gaps, *known_gaps, *_the_view_s_gap(self)])",
     "                                 gaps=[*gaps, *found_gaps, *known_gaps])",
     _only("test_the_manifest_counts_the_distillate_the_view_left_out")),

    ("the index sends a direct distillate to every conversation", SEARCH,
     "               \"(items.kind != 'distillate' OR items.private = 0 OR "
     "items.conversation = ?)\"]",
     "               \"(items.kind != 'distillate' OR 1 = 1 OR items.conversation = ?)\"]"),

    ("a distillate is indexed as a plain document", ITEMS,
     "    kind = DOCUMENT if distilled is None else DISTILLATE",
     "    kind = DOCUMENT"),

    ("a distillate's conversation is not kept in the index", ITEMS,
     "    if distilled is not None:\n        base.update(private=distilled[0], "
     "conversation=distilled[1],\n"
     "                    origin_kind=\"private\" if distilled[0] else \"room\")\n",
     ""),

    # ── 3. a quiet conversation, distilled once per span, through the semaphore, naming nobody ─
    ("the base is not re-read for what was distilled since", AUTHORING,
     "        if target.exists() or (latest and latest > after):",
     "        if target.exists():"),

    ("the distillate is written outside the semaphore", MODULE,
     "            return self._checked_write(\n                act=\"distil a conversation\"",
     "            return (lambda **kw: kw[\"write\"]())(\n                act=\"distil a "
     "conversation\""),

    ("a pass distils under the semaphore", DISTIL,
     "    if semaphore.held_here(project):\n        raise semaphore.ModelUnderSemaphore(",
     "    if False:\n        raise semaphore.ModelUnderSemaphore("),

    ("the model distils under the semaphore", DISTIL,
     "        refuse_a_model_here(PHASE)\n", ""),

    ("what the model wrote is written with its names", DISTIL,
     "        items = [scrub(item, people) for item in getattr(reading, name)]",
     "        items = list(getattr(reading, name))"),

    ("the model is handed the lines with their names", DISTIL,
     "                         text=scrub(str(s.text).strip(), people)) for s in spoken)",
     "                         text=str(s.text).strip()) for s in spoken)"),

    ("a speaker is handed to the model by id", DISTIL,
     "    return SAID_AS.get(person(project, str(getattr(line, \"actor\", \"\") or \"\")).role, "
     "\"a client\")",
     "    return str(getattr(line, \"actor\", \"\") or \"\")"),

    ("a line said in a group to somebody else is handed over", DISTIL,
     "    addressed = [s for s in taken if s.addressed]",
     "    addressed = list(taken)"),

    ("a conversation still talking is distilled", DISTIL,
     "        elif newest is None or newest > cutoff:",
     "        elif newest is None:"),

    ("a span is unbounded", DISTIL,
     "        if len(taken) >= MAX_LINES or size + len(s.text) > MAX_CHARS:",
     "        if False:"),

    ("a span starts at the conversation's first line, whatever was distilled", DISTIL,
     "        fresh = sorted((s for s in held if str(s.ts) > after), key=lambda s: str(s.ts))",
     "        fresh = sorted(held, key=lambda s: str(s.ts))"),

    ("an address and a mention are kept", DISTIL,
     "    text = _MENTION.sub(SOMEONE, _EMAIL.sub(\"[an address]\", str(text or \"\")))",
     "    text = str(text or \"\")"),

    ("a name spelled in another case is kept", DISTIL,
     "        text = re.sub(rf\"(?<![\\w.-])(?:{names})(?![\\w-])\", SOMEONE, text, "
     "flags=re.IGNORECASE)",
     "        text = re.sub(rf\"(?<![\\w.-])(?:{names})(?![\\w-])\", SOMEONE, text)"),

    ("a private conversation's distillate is labelled for the room", DISTIL,
     "    return turn_audience(person(project, who), private=True) if who else CLIENT",
     "    return CLIENT"),

    ("a direct distillate lands in the room's folder", DISTIL,
     "    return distillate_path(private=span.private, digest=span.digest,",
     "    return distillate_path(private=False, digest=span.digest,"),

    ("what was distilled is never read back", DISTIL,
     "                if until:\n                    out[folder.name] = max(out.get(folder.name, "
     "\"\"), until)",
     "                if False:\n                    out[folder.name] = max(out.get(folder.name, "
     "\"\"), until)"),

    ("a pass distils without bound", DISTIL,
     "        if n >= limit or (deadline is not None and clock() > deadline):",
     "        if deadline is not None and clock() > deadline:"),

    ("the documents' pass has a model read a distillate again", INGEST,
     "            and facts.distillate_of(record.path) is None)",
     "            )"),

    ("the documents' pass announces a distillate", INGEST,
     "    if facts.distillate_of(record.path) is not None:\n        return None",
     "    if False:\n        return None",
     _only("test_a_distillate_a_pass_ingests_is_announced_to_nobody")),

    ("the knowledge tick distils nothing", WORKFLOW,
     "        if workflow.patched(\"conversations-distilled\"):",
     "        if False:", TICK),

    ("the worker does not register the distillation", WORKER,
     "    ingest_documents, distil_conversations, remember_conversations,\n",
     "    ingest_documents, remember_conversations,\n", TICK),

    # ── 4. saved when confirmed ───────────────────────────────────────────────────────────────
    ("a yes the semaphore refused is lost with its proposal", CONFIRM,
     "    if _refused_for_contention(module, before):",
     "    if False:"),

    ("a write the semaphore refused is not counted as refused", MODULE,
     "            outcomes.append(\"refused\")\n            return _could_not(semaphore_busy(",
     "            return _could_not(semaphore_busy("),

    ("a yes that wrote something is staged again", CONFIRM,
     "    return bool(outcomes) and outcomes[0] == \"refused\" and \"written\" not in outcomes",
     "    return \"refused\" in outcomes"),

    ("a decision confirmed is drafted as a requirement instead of written", CONFIRM,
     "    \"decision\": _confirm_decision,\n", ""),
]
