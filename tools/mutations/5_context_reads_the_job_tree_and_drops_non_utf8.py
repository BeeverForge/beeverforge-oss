"""A job's rules come from the commit it started from, and a non-UTF-8 one is dropped by name (#5,
#427).

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/5_context_reads_the_job_tree_and_drops_non_utf8.py
"""

CONTEXT_TEST = "tests/test_context.py"
UTF8_TEST = "tests/test_a_utf16_document_does_not_stop_build_context.py"
BASE_TEST = "tests/test_a_jobs_rules_are_read_at_its_base_commit.py"
TEST = BASE_TEST

MACHINE = "beeverforge/orchestrator/machine.py"
CONTEXT = "beeverforge/orchestrator/context.py"
RULES = "beeverforge/orchestrator/base_rules.py"
WORKTREE = "beeverforge/adapters/sandbox/worktree.py"
SIZE_RULE = "beeverforge/orchestrator/size_rule.py"

MUTATIONS = [
    # ── #5: where a job's rules are read ─────────────────────────────────────────────────────────
    ("a job's rules come from the operator's base clone again", MACHINE,
     "        with base_rules.as_the_base_has_them(ws, self.manifest, getattr(self, \"_profile\", "
     "None),\n"
     "                                             otherwise=self.repo_path) as rules:\n",
     "        with base_rules.as_the_base_has_them(None, self.manifest, "
     "getattr(self, \"_profile\", None),\n"
     "                                             otherwise=self.repo_path) as rules:\n"),
    ("a checkout git cannot read is read from the job's working tree", MACHINE,
     "        with base_rules.as_the_base_has_them(ws, self.manifest, getattr(self, \"_profile\", "
     "None),\n"
     "                                             otherwise=self.repo_path) as rules:\n",
     "        with base_rules.as_the_base_has_them(ws, self.manifest, getattr(self, \"_profile\", "
     "None),\n"
     "                                             otherwise=tree) as rules:\n"),
    ("a job's rules come from its working tree, where the change rewrites them", MACHINE,
     "            return self._context_under(rules, tree, ticket, ws, sizing=sizing)\n",
     "            return self._context_under(tree, tree, ticket, ws, sizing=sizing)\n"),
    ("the tree the agent opens is read as the base clone", MACHINE,
     "        tree = ws.host_path if ws is not None and ws.host_path is not None else "
     "self.repo_path\n",
     "        tree = self.repo_path\n"),
    ("the review goes on reading the base clone", MACHINE,
     "                getattr(self, \"_job_tree\", None), self.manifest, None,\n",
     "                None, self.manifest, None,\n"),
    ("the review is never told which workspace is the job's", MACHINE,
     "        self._job_tree = ws  # whose base commit the project's own rules are read at (#5)\n",
     ""),
    ("a constraint link out of the repository is read", CONTEXT,
     "        p = _inside(repo_path, relative, named_by=\"docs.constraints\")\n",
     "        p = p\n"),
    ("the index names the base commit's documents, not the ones the agent opens", CONTEXT,
     "    indexed = index_path or repo_path\n", "    indexed = repo_path\n"),
    ("a size rule the base dropped is taken from the base clone", MACHINE,
     "        if not sizing:\n            ctx.size_rule = \"\"\n",
     "        if not sizing:\n            ctx.size_rule = \"\"\n"
     "        elif not ctx.size_rule:\n"
     "            ctx.size_rule = build_context(\n"
     "                self.manifest, self.repo_path, ticket).size_rule\n"),
    ("the planner's size-rule gate reads the rule from the job's working tree again", MACHINE,
     "        with base_rules.as_the_base_has_them(\n"
     "                ws, self.manifest, getattr(self, \"_profile\", None),\n"
     "                otherwise=self.repo_path) as rules:\n"
     "            read = read_size_rule(self.manifest, rules)\n",
     "        read = read_size_rule(self.manifest, (ws.host_path if ws else None) "
     "or self.repo_path)\n",
     "tests/test_size_rule.py"),
    ("the base is the local branch, which is behind the forge", RULES,
     "    if ws.base_commit:\n        return ws.base_commit\n"
     "    if ws.rules_commit:\n        return ws.rules_commit\n"
     "    commit = base_red.resolve_in_checkout(ws.base_branch, host)\n",
     "    if ws.rules_commit:\n        return ws.rules_commit\n"
     "    commit = base_red.resolve_in_checkout(ws.base_branch, host)\n"),
    ("a base named only by its branch is not read", RULES,
     "    if ws.base_commit:\n        return ws.base_commit\n"
     "    if ws.rules_commit:\n        return ws.rules_commit\n"
     "    commit = base_red.resolve_in_checkout(ws.base_branch, host)\n",
     "    if ws.base_commit:\n        return ws.base_commit\n"
     "    if ws.rules_commit:\n        return ws.rules_commit\n"
     "    commit = \"\"\n"),
    ("a base named only by its branch is resolved again on every pass", RULES,
     "    ws.rules_commit = commit\n", "    pass\n"),
    ("pinning the rules commit also moves the diff base", RULES,
     "    ws.rules_commit = commit\n", "    ws.base_commit = commit\n"),
    ("a replacement ref the agent wrote is read as the base commit", RULES,
     "options=[*gitpin.HOOKLESS, \"--no-replace-objects\"],",
     "options=[*gitpin.HOOKLESS],"),
    ("an object git gives back is read without checking its hash", RULES,
     "        if found != kind or _content_sha(found, content, len(sha)) != sha:\n",
     "        if False:\n"),
    ("a rewritten tree object is not checked against its id", RULES,
     "    _objects(host, sorted(trees), kind=\"tree\")\n",
     "    pass\n"),
    ("a missing object may trigger the configured promisor remote on the host", RULES,
     "                            timeout=_GIT_TIMEOUT, input=said, text=False, "
     "extra_env=_GIT_ENV)\n",
     "                            timeout=_GIT_TIMEOUT, input=said, text=False)\n"),
    ("a local-forge resume resolves main again instead of the branch's fork point", WORKTREE,
     "    return (out.strip() or None) if rc == 0 else None\n",
     "    return None\n"),
    ("the size rule keeps its byte order mark", SIZE_RULE,
     "        text = doc.read_text(encoding=\"utf-8-sig\").strip()\n",
     "        text = doc.read_text(encoding=\"utf-8\").strip()\n",
     "tests/test_size_rule.py"),
    ("the repository's links are not written", RULES,
     "    for path, sha in links.items():\n        _place(folder, path).symlink_to(",
     "    for path, sha in []:\n        _place(folder, path).symlink_to("),
    ("a named file is not followed through its links", RULES,
     "    leads_to = {_through_links(folder, name) for name in [*named, *links]}\n",
     "    leads_to = set(named)\n"),
    ("a named file that is no .md is not read", RULES,
     "    rest = [path for path in leads_to if path in files and not path.endswith(\".md\")]\n",
     "    rest = []\n"),
    ("the files a profile names are not read", RULES,
     "        named |= {*profile.replaced_guidelines().values(), *profile.extra_guidelines()}\n",
     "        pass\n"),
    ("the size rule is not read", RULES,
     "    if manifest.docs.size_rule:\n        named.add(manifest.docs.size_rule)\n", ""),
    ("the whole repository is copied for every pass", RULES,
     "    documents = [path for path in files if path.endswith(\".md\")]\n",
     "    documents = list(files)\n"),
    ("a tree that names a parent folder is written outside", RULES,
     "    if not at.parent.resolve().is_relative_to(folder):\n", "    if False:\n"),
    ("an object git lost is read as the next one's bytes", RULES,
     "        if len(header) != 3:\n", "        if not header:\n"),
    ("a base git cannot read stops the job", RULES,
     "        except (_Unread, gitowner.Refused, OSError, ValueError,\n",
     "        except (gitowner.Refused, OSError, ValueError,\n"),
    ("rules read from elsewhere are not said", RULES,
     "            _log.warning(\"the project's rules could not be read from the commit "
     "this job started \"\n",
     "            _log.debug(\"the project's rules could not be read from the commit "
     "this job started \"\n"),
    ("the folder of rules stays on the machine", RULES,
     "    with tempfile.TemporaryDirectory(prefix=\"beeverforge-rules-\") as made:\n"
     "        folder = Path(made).resolve()\n",
     "    if True:\n"
     "        folder = Path(tempfile.mkdtemp(prefix=\"beeverforge-rules-\")).resolve()\n"),

    # ── #427: a document that is not UTF-8 ───────────────────────────────────────────────────────
    ("the document is decoded with the locale's encoding and keeps its BOM", CONTEXT,
     "    full = path.read_text(encoding=\"utf-8-sig\")\n",
     "    full = path.read_text(encoding=\"utf-8\")\n",
     UTF8_TEST),
    ("a non-UTF-8 document raises a raw UnicodeDecodeError again", CONTEXT,
     "    try:\n"
     "        return _read(path, source=source, name=name, open_at=open_at)\n"
     "    except UnicodeDecodeError as exc:\n",
     "    try:\n"
     "        return _read(path, source=source, name=name, open_at=open_at)\n"
     "    except LookupError as exc:\n",
     UTF8_TEST),
    ("a dropped non-UTF-8 document is not traced", CONTEXT,
     "        _dropped(trace, layer, name, UNREADABLE, f\"not UTF-8 ({exc.reason}) — save "
     "it as UTF-8\")\n",
     "        pass\n",
     UTF8_TEST),
    ("a dropped non-UTF-8 document is not logged by name", CONTEXT,
     "        _log.warning(\"%s — the agent runs WITHOUT it.\", _not_utf8(name, exc))\n",
     "        pass\n",
     UTF8_TEST),
    ("constraints bypass the named drop", CONTEXT,
     "        read = _read_or_dropped(p, source=\"docs.constraints\", name=relative, "
     "open_at=relative,\n"
     "                                trace=trace, layer=\"docs.constraints\")\n",
     "        read = _read(p, source=\"docs.constraints\", name=relative, open_at=relative)\n",
     UTF8_TEST),
    ("project guidelines bypass the named drop", CONTEXT,
     # re-pinned for #1008: the project-guideline loop now catches its own stat and read errors
     "            read = _read_or_dropped(doc, source=named_by, name=g, open_at=g,\n"
     "                                    trace=trace, layer=named_by, catch_oserror=False)\n",
     "            read = _read(doc, source=named_by, name=g, open_at=g)\n",
     UTF8_TEST),
    ("a non-UTF-8 replacement is traced as missing instead of unreadable", CONTEXT,
     "                    _dropped(trace, layer, substitute, UNREADABLE, _not_utf8(substitute, "
     "exc))\n",
     "                    _dropped(trace, layer, substitute, MISSING, substitute)\n",
     UTF8_TEST),
    ("the doctor's sizing reads a non-UTF-8 constraint and crashes", CONTEXT,
     "            constraints.append(doc.read_text(encoding=\"utf-8-sig\")[:_MAX_DOC_CHARS])\n"
     "        except (OSError, UnicodeDecodeError):\n",
     "            constraints.append(doc.read_text(encoding=\"utf-8-sig\")[:_MAX_DOC_CHARS])\n"
     "        except LookupError:\n",
     UTF8_TEST),
]
