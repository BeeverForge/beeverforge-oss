"""ADR-0052 D15, proven by breaking it — a knowledge source beside the product's own, off by default.

NINE CLAIMS:

  1. **Off is the core as it was.** Unset or `none` — or on, for a product not bound to it —
     nothing is searched and the role's prompt names no file of it (the pack and the prompts are
     also held to recorded files, byte for byte, by
     `tests/test_without_a_knowledge_source_the_product_role_is_byte_for_byte_as_recorded.py`).
  2. **On, one file of passages under the core's labels.** Everything the service sent of a
     passage fenced, its text and its fields alike; never more than the engine's own search hands.
  3. **One search, beside the product's own, as this product's role.** The engine's query, the
     product, the places read natively left out, this product's token; once a turn; a redirect is
     not followed. NO PERSON unless the product's binding asks (claim 9).
  4. **The bound, and a service that does not answer is one line.** What had arrived by the bound
     is written; a service down is not asked again for a minute; a short `Retry-After` is waited
     for once and never in a loop; a stream larger than a search is none.
  5. **One token per product.** A token two products name is refused; no token is written, and a
     workload in a worktree box reads none.
  6. **Nothing is handed twice.** A passage the role reads natively is dropped before the cut —
     and a path alone never drops one: another repository's file of the same name is kept.
  7. **Superseded is history, never current.** A passage the source marks superseded is only ever
     listed under the end of its chain among the cards handed, else left out and counted; one
     whose requirements of this product all no longer hold is marked as history.
  8. **The reader ends with the turn's wait, and weighs little.** A stream that never ends is
     closed at the bound; a few times eight passages are weighed, the index asked once a turn and
     not at all for a search that found nothing (review of eab49b8).

  9. **A turn names its person only when the binding asks (#916).** The identity's subject, never
     text from the turn, sent as `Knowledge-Person` to a row that takes `person`; a binding that
     does not ask, a turn with nobody identified and a row that does not take it send none and
     still search; a 403 for an unknown person is one gap line that names no one. Held by
     `tests/test_a_turns_search_of_beeverforge_knowledge_can_name_the_person_asking.py`.

The guard under test is `tests/test_the_product_role_reads_beeverforge_knowledge_when_switched_on.py`,
whose service is real HTTP on this machine.
"""

TEST = "tests/test_the_product_role_reads_beeverforge_knowledge_when_switched_on.py"
NAMES = ("tests/test_a_turns_search_of_beeverforge_knowledge_can_name_the_person_asking.py")
OFF = "tests/test_without_a_knowledge_source_the_product_role_is_byte_for_byte_as_recorded.py"

REGISTRY_FILE = "beeverforge/registry.py"
REGISTRY = "beeverforge/adapters/knowledge_source/registry.py"
SERVICE = "beeverforge/adapters/knowledge_source/service.py"
FOUND = "beeverforge/product/knowledge_found.py"
MODULE = "beeverforge/product/module.py"
ROLE = "beeverforge/product/role.py"
WORKTREE = "beeverforge/adapters/sandbox/worktree.py"

MUTATIONS = [
    # ── 1. off is the core as it was ────────────────────────────────────────────────────────────
    ("the add-on is ON by default: a deployment that said nothing searches the service", REGISTRY,
     "DEFAULT_KIND = OFF\n", 'DEFAULT_KIND = "beeverforge-knowledge"\n', OFF),

    ("`none` is read as switched on", REGISTRY,
     "    return kind() != OFF\n", "    return True\n", OFF),

    ("a product not bound to the service is searched like one that is", REGISTRY,
     "    return kind() != SERVICE or settings_of(project) is not None\n", "    return True\n",
     OFF),

    # re-pinned 2026-12-01: the line follows whether this pass's pack holds the file (review of #661)
    ("the prompt names the file of passages for a pack that does not hold it", ROLE,
     '            *_knowledge_line(where, reads="knowledge" in self.mounted),\n'
     '            self._looked_up_line(),',
     "            *_knowledge_line(where, reads=True),\n            self._looked_up_line(),", OFF),

    ("every pack is said to hold the source's file", MODULE,
     "        self._knowledge_said = bool(into) and bool(known or known_gaps)\n",
     "        self._knowledge_said = bool(into)\n"),

    ("the doors name the source's file whatever the pack holds", MODULE,
     "        if knowledge:\n            from beeverforge.product.knowledge_found import FILE\n",
     "        if True:\n            from beeverforge.product.knowledge_found import FILE\n"),

    ("the doors never name the source's file", MODULE,
     '        knowledge = bool(getattr(self, "_knowledge_said", False))\n',
     "        knowledge = False\n"),

    ("the doctor fails a product not bound to the service", "beeverforge/doctor.py",
     "    if not registry.reads_for(project):\n", "    if False:\n"),

    # re-pinned 2026-12-01: the line follows whether this product reads the source
    ("the prompt names the file of passages with the axis off", ROLE,
     "        return []\n    name = registry.display_name()\n",
     "        pass\n    name = registry.display_name()\n"),

    # ── 2. on, one file of passages under the core's labels ─────────────────────────────────────
    ("the file is never handed to the pack", MODULE,
     "        found = {**found, **attached, **known}\n",
     "        found = {**found, **attached}\n"),

    # re-pinned 2026-12-01: the fence holds the passage's fields with its text (review of eab49b8)
    ("a passage is written without its fence", FOUND,
     '        lines += [MATERIAL, *_fenced(_block(card.passage, name)), ""]',
     '        lines += [MATERIAL, _block(card.passage, name), ""]'),

    ("a passage's fields are written outside its fence, as the file's own lines", FOUND,
     '        lines += [MATERIAL, *_fenced(_block(card.passage, name)), ""]',
     '        lines += [*_about(card.passage, name), MATERIAL, *_fenced(card.passage.excerpt), ""]'),

    ("the languages still searched are read however many", SERVICE,
     '        pending=tuple(_texts(said.get("searching_also_in"))[:MAX_PENDING]) if pending else (),',
     '        pending=tuple(_texts(said.get("searching_also_in"))) if pending else (),'),

    ("the languages still searched are one line however long", FOUND,
     "            *([f\"still searching in: {_line(', '.join(found.pending))}\"] if found.pending",
     "            *([f\"still searching in: {', '.join(found.pending)}\"] if found.pending"),

    ("every passage found is handed, however many", FOUND,
     "                 for n, passage in enumerate(current[:HANDED], start=1)), left_out",
     "                 for n, passage in enumerate(current, start=1)), left_out"),

    ("a field keeps the line breaks the service sent", FOUND,
     '_NOT_ON_ONE_LINE = re.compile(r"[\\x00-\\x1f\\x7f`]")',
     '_NOT_ON_ONE_LINE = re.compile(r"[\\x7f`]")'),

    ("a fence no longer than the backticks it holds", FOUND,
     '    fence = "`" * max(3, longest + 1)\n', '    fence = "```"\n'),

    ("an address of any scheme is written as one", SERVICE,
     '    return value if parts.scheme in ("http", "https") and parts.netloc else None\n',
     "    return value\n"),

    ("a document id the service shaped as it liked is written", SERVICE,
     "    return str(uuid.UUID(_text(value)))\n", "    return _text(value)\n"),

    # ── 3. one search, beside the product's own, as this product's role ────────────────────────
    ("the search waits for the product's own search to end", MODULE,
     "        _the_knowledge_search(self)\n        name = getattr(self.project, \"name\", \"\") or \"\"\n",
     "        name = getattr(self.project, \"name\", \"\") or \"\"\n"),

    ("the message is searched without the lines before it", MODULE,
     '            query_of(question, str(getattr(module, "_said_before", "") or "")),',
     "            question,"),

    ("nothing is left out", SERVICE,
     "    if excluding:\n        body[EXCLUDING_FIELD]", "    if False:\n        body[EXCLUDING_FIELD]"),

    ("the product its context repository declares is not sent", MODULE,
     '    return str(getattr(docs, "product", "") or "").strip()\n', '    return ""\n'),

    ("the token is not sent", SERVICE,
     '                            headers={"Authorization": f"Bearer {_the_token(self.token_env)}",',
     '                            headers={"Authorization": "Bearer",'),

    ("the service is searched again for every pack the turn writes", MODULE,
     '    if "_knowledge_asked" not in vars(module):\n', "    if True:\n"),

    ("a redirect is followed, and the token goes where it points", SERVICE,
     "follow_redirects=False,", "follow_redirects=True,"),

    # ── 4. the bound, and a service that does not answer ────────────────────────────────────────
    ("the turn waits for the whole search, past the bound", FOUND,
     "        self._done.wait(timeout=max(0.0, self.deadline - _now()))\n",
     "        self._done.wait()\n"),

    ("what had not arrived by the bound is not said", FOUND,
     "        self.complete = done and failed is None and not latest.pending\n",
     "        self.complete = True\n"),

    ("a service too slow is asked again at once", FOUND,
     '                why = f"it did not answer within {self.bound:g} seconds"\n'
     "                _pause(self.kind, why)\n",
     '                why = f"it did not answer within {self.bound:g} seconds"\n'),

    ("a paused service is asked all the same", FOUND,
     "        if _now() < until:\n", "        if False:\n"),

    ("a refusal pauses the service like a timeout", FOUND,
     "                if isinstance(failed, Unreachable):\n", "                if True:\n"),

    ("a short Retry-After is never waited for", SERVICE,
     "                            if wait is None or wait > SHORT_WAIT_SECONDS:\n",
     "                            if True:\n"),

    ("a stream larger than its bound is read whole", SERVICE,
     "        if read > MAX_STREAM_BYTES:\n", "        if False:\n"),

    ("a token is sent in clear to another machine", SERVICE,
     '    if parts.scheme == "http" and not _loopback(host):\n', "    if False:\n"),

    ("a bound above the most is taken", REGISTRY,
     "    if not math.isfinite(seconds) or not 0 < seconds <= MOST_BOUND_SECONDS:\n",
     "    if not math.isfinite(seconds) or not 0 < seconds:\n"),

    # ── 5. one token per product ────────────────────────────────────────────────────────────────
    ("a token another product names too is sent", SERVICE,
     "        if other := _shared_with(project, token_env):\n", '        if other := "":\n'),

    # re-pinned 2026-12-01: a refusal's words are read off its status and its body's reason
    ("a refusal carries the token", SERVICE,
     '        raise NotAsked(f"it {_refused(response)}")\n',
     '        raise NotAsked(f"it {_refused(response)} '
     '({response.request.headers.get(\'authorization\')})")\n'),

    ("a 403 is always the token's, never the licence's end", SERVICE,
     "        if reason == LICENCE_ENDED_REASON:\n", "        if False:\n"),

    ("a token read under two spellings is two tokens", SERVICE,
     '    return ("answers", answering) if answering else _variable(reference)\n',
     "    return _variable(reference)\n"),

    # re-pinned 2026-12-01: `_shared_with` reads the entries as written too (review of #661)
    ("a token named by an entry that does not build reaches the workload", SERVICE,
     "    try:\n        entries = ProjectRegistry().entries_as_written()\n    except Exception:",
     "    try:\n        entries = {name: project.model_dump() for name, project\n"
     "                   in ProjectRegistry().each_that_builds().items()}\n    except Exception:"),

    ("a token another product's broken entry names is not seen as shared", SERVICE,
     "        own = product_key(project)\n        entries = ProjectRegistry().entries_as_written()\n",
     "        own = product_key(project)\n"
     "        entries = {name: project.model_dump() for name, project\n"
     "                   in ProjectRegistry().each_that_builds().items()}\n"),

    ("a registry that cannot be read is read as one where no product shares the token", SERVICE,
     '        raise NotAsked("the registry could not be read, so whether another product names the '
     'same "\n                       "token is unknown") from None\n',
     '        return ""\n'),

    ("a declared box.env credential is withheld on a registry nobody can read", SERVICE,
     '        "KNOWLEDGE" in name.upper() if name in handed else could_name_a_token(name)))\n',
     "        could_name_a_token(name)))\n"),

    ("a declared variable named like the source is handed on a registry nobody can read", SERVICE,
     '        "KNOWLEDGE" in name.upper() if name in handed else could_name_a_token(name)))\n',
     "        False if name in handed else could_name_a_token(name)))\n"),

    ("the worktree box declares nothing to the fail-closed rule", WORKTREE,
     "    withheld = withheld_from(env, spare=_HARNESS_LOGIN, declared=kept)\n",
     "    withheld = withheld_from(env, spare=_HARNESS_LOGIN)\n"),

    ("the container box declares nothing to the fail-closed rule",
     "beeverforge/adapters/sandbox/container.py",
     "        withheld = withheld_from(self.extra_env, declared=self.extra_env)\n",
     "        withheld = withheld_from(self.extra_env)\n"),

    ("the doctor of a deployment with the source off prints a knowledge line",
     "beeverforge/doctor.py",
     '                          if getattr(project, "product", None) and _knowledge_switched_on()\n',
     '                          if getattr(project, "product", None)\n'),

    ("a registry that cannot be read is read as one naming no token", SERVICE,
     "                    exc_info=True)\n        return None\n",
     "                    exc_info=True)\n        return frozenset()\n"),

    ("no name is one a knowledge token could have", SERVICE,
     '    return holds_a_credential(name.upper()) or "KNOWLEDGE" in name.upper()\n',
     "    return False\n"),

    ("failing closed takes the harness its own login", SERVICE,
     "    spared, handed = set(spare), set(declared)\n",
     "    spared, handed = set(), set(declared)\n"),

    ("a workload in a worktree box reads a product's token", WORKTREE,
     "    for var in withheld:\n        env.pop(var, None)\n",
     "    for var in ():\n        env.pop(var, None)\n"),

    ("a workload in a worktree box gets a product's token back through box.env", WORKTREE,
     " - set(_PANEL_SECRET_VARS) - withheld):", " - set(_PANEL_SECRET_VARS)):"),

    # ── 6. nothing is handed twice ──────────────────────────────────────────────────────────────
    # re-pinned 2026-12-01: the repository test is one function, `_in`
    ("a passage of the context repository is handed", FOUND,
     "            return CONTEXT\n", '            return ""\n'),

    ("another repository's card is dropped as one of the board", FOUND,
     '        if url and any(url == card or url.endswith(f"/{card}") for card in self.cards):\n',
     "        if url and any(url.endswith(card) for card in self.cards):\n"),

    ("a card of the board is handed", FOUND,
     "            return CARD\n", '            return ""\n'),

    ("a document the product's own search handed is handed again", FOUND,
     "            return DOCUMENT\n", '            return ""\n'),

    ("a near copy of a native hit is handed", FOUND,
     "            return COPY\n", '            return ""\n'),

    # re-pinned 2026-12-01: the index is asked for the addresses' tails alone (review of eab49b8)
    ("a document the index holds but this turn did not hand is handed", MODULE,
     "        index_paths=functools.partial(_paths_the_index_holds, module.project),",
     "        index_paths=lambda _paths: frozenset(),"),

    ("a path alone drops a passage, whatever its text", FOUND,
     "        if any(_copied(runs, self.text_at(path)) for path in sorted(held & tails)):\n",
     "        if any(True for path in sorted(held & tails)):\n"),

    ("the index's text of a document never reaches the net", MODULE,
     "        text_at=functools.partial(_text_the_index_holds, module.project),",
     '        text_at=lambda _path: "",'),

    ("the index is asked once for each passage, not once a turn", FOUND,
     "            why = self.why_dropped(passage, held=held)\n",
     "            why = self.why_dropped(passage)\n"),

    ("every passage found is weighed, however many", FOUND,
     "        kept, self.dropped = native.sieve(latest.passages[:WEIGHED])\n",
     "        kept, self.dropped = native.sieve(latest.passages)\n"),

    ("every hit of a stream is read, however many", SERVICE,
     '        query=query, passages=tuple(_passage(hit) for hit in said["hits"][:MAX_HITS]),',
     '        query=query, passages=tuple(_passage(hit) for hit in said["hits"]),'),

    ("the index is read for a search that found nothing to weigh", MODULE,
     "        module._known_before = (asked.found(lambda: _read_natively_this_turn(module))",
     "        module._known_before = (asked.found(_read_natively_this_turn(module))"),

    ("the reader keeps reading a stream after the turn stopped waiting", SERVICE,
     "        if stop is not None and stop.is_set():\n            return\n",
     "        if False:\n            return\n"),

    ("the row is never handed the turn's stop", FOUND,
     '        stop = {"stop": self._stop} if _takes(source.search, "stop") else {}\n',
     "        stop = {}\n"),

    ("the turn reads what the search found before whether it is done", FOUND,
     "        done = self._done.is_set()\n        latest, failed = self._latest, self._failed\n",
     "        latest, failed = self._latest, self._failed\n        done = self._done.is_set()\n"),

    ("a container box is handed a product's token through box.env",
     "beeverforge/adapters/sandbox/container.py",
     "            if var not in seen and var not in withheld and (value := lookup(var).value):",
     "            if var not in seen and (value := lookup(var).value):"),

    ("another product's page is read against this product's requirements", FOUND,
     '                      standing_of(passage, requirements or {}) if ours(passage) else "")',
     "                      standing_of(passage, requirements or {}))"),

    ("the product's own repositories never reach the net", MODULE,
     "        own=frozenset(place_of(each) for each in _the_products_own(module) if each))",
     "        own=frozenset())"),

    ("a registry written with the source off gains a knowledge key",
     "beeverforge/contracts/product.py",
     '            written.pop("knowledge")\n', "            pass\n", OFF),

    ("the certify pack keeps the value of a product's knowledge token",
     "beeverforge/certify/pack.py",
     "        named.update(_knowledge_token(p))\n", ""),

    ("the certify pack keeps the name of a product's knowledge token",
     "beeverforge/certify/pack.py",
     "        names.update(_knowledge_token(p))\n", ""),

    # ── 7. superseded, never handed as current ──────────────────────────────────────────────────
    ("a superseded passage is handed as a card of its own", FOUND,
     "    current = [passage for passage in passages if passage.superseded_by is None]\n",
     "    current = list(passages)\n"),

    ("a superseded passage whose successor was not handed is listed under nothing, uncounted",
     FOUND, "            left_out += 1\n", "            pass\n"),

    ("a chain is not followed: only the first successor is looked for", FOUND,
     "        here = following\n", "        return following.document_id\n"),

    ("a card lists every passage it replaced, however many", FOUND,
     "        if under is not None and len(under) < HISTORY_PER_CARD:\n",
     "        if under is not None:\n"),

    ("a passage that also cites a live requirement is called history", FOUND,
     '    if not cited or any(requirements[n]["status"] == CURRENT for n in cited):\n',
     "    if not cited:\n"),

    ("the requirements' standing never reaches the net", MODULE,
     "        requirements=_requirements_standing(module),", "        requirements={},"),

    ("a passage is written whole, however long", FOUND,
     "    if len(said) <= EXCERPT_CHARS:\n", "    if True:\n"),

    ("the drops are counted after the cut", FOUND,
     "        kept, self.dropped = native.sieve(latest.passages[:WEIGHED])\n",
     "        kept, self.dropped = native.sieve(latest.passages[:HANDED])\n"),

    # ── 9. a turn names its person only when the binding asks (#916) ────────────────────────────
    ("the person is never sent as `Knowledge-Person`", SERVICE,
     "    return {PERSON_HEADER: said}\n", "    return {}\n", NAMES),

    ("a person that could end the header line is sent", SERVICE,
     "    elif not said.isascii() or not said.isprintable():\n",
     "    elif False:\n", NAMES),

    ("a person too long for a header is sent", SERVICE,
     "    if len(said) > MAX_PERSON_CHARS:\n", "    if False:\n", NAMES),

    ("a person left out of the search is left out without a word", SERVICE,
     '    log.warning("BEEVERFORGE_KNOWLEDGE_PERSON_NOT_SENT reason=%s — searched without naming the "\n'
     '                "person", reason)\n', "    pass\n", NAMES),

    ("a 403 for an unknown person is blamed on the token", SERVICE,
     "        if reason == PERSON_UNKNOWN_REASON:\n", "        if False:\n", NAMES),

    # the service's own body names the person (its `detail` says who), so a sentence that repeats
    # the body repeats the subject: `read` is the body `_refused` has just read
    ("a 403 for an unknown person says who", SERVICE,
     '            return "did not search: the person asking is not known there (HTTP 403)"\n',
     '            return f"did not search: the person asking is not known there ({read.decode(errors=\'replace\')})"\n', NAMES),

    ("a row is never handed the person", FOUND,
     '        named = {"person": person} if person and _takes(source.search, "person") else {}\n',
     "        named = {}\n", NAMES),

    ("a row that does not take `person` is handed it, and fails", FOUND,
     '        named = {"person": person} if person and _takes(source.search, "person") else {}\n',
     '        named = {"person": person} if person else {}\n', NAMES),

    ("the binding's setting is read as on for every product", REGISTRY,
     '    return getattr(settings_of(project), "names_person", False) is True\n',
     "    return True\n", NAMES),

    ("a turn names its person whatever the binding says", MODULE,
     "            or not registry.names_person(module.project)):\n",
     "            ):\n", NAMES),

    ("a guest of a chat vendor is named to the service", MODULE,
     "    if (not who or is_guest(who) or is_shell(getattr(module, \"_facts_via\", \"\"))\n",
     "    if (not who or is_shell(getattr(module, \"_facts_via\", \"\"))\n", NAMES),

    ("the shell user of a CLI turn is named to the service", MODULE,
     "    if (not who or is_guest(who) or is_shell(getattr(module, \"_facts_via\", \"\"))\n",
     "    if (not who or is_guest(who)\n", NAMES),

    ("the door a speaker came through is forgotten", MODULE,
     '        self._facts_via = str(getattr(speaker, "via", "") or "")\n',
     '        self._facts_via = ""\n', NAMES),

    ("the CLI does not mark its turns as the shell's", "beeverforge/actions/catalog.py",
     'via=getattr(by, "via", "") or "api",\n                      context=looking',
     'via="api",\n                      context=looking', NAMES),

    ("a registry write adds `names_person: false` to a binding that never said it", REGISTRY_FILE,
     "        _leave_unsaid_what_the_entry_did_not_say(raw, dumped)\n", "        pass\n", NAMES),

    ("the person is read from the turn's own text", MODULE,
     "excluding=_read_natively(module), person=_the_knowledge_person(module))",
     'excluding=_read_natively(module), person=str(getattr(module, "_question", "")))', NAMES),
]
