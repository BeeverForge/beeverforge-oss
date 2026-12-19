"""Job documents come from the job's checkout, and a non-UTF-8 one is dropped by name (#5, #427).

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/5_context_reads_the_job_tree_and_drops_non_utf8.py
"""

CONTEXT_TEST = "tests/test_context.py"
UTF8_TEST = "tests/test_a_utf16_document_does_not_stop_build_context.py"
TEST = CONTEXT_TEST

MACHINE = "beeverforge/orchestrator/machine.py"
CONTEXT = "beeverforge/orchestrator/context.py"

MUTATIONS = [
    ("context documents come from the stale base clone again", MACHINE,
     "        tree = ws.host_path if ws is not None and ws.host_path is not None else "
     "self.repo_path\n",
     "        tree = self.repo_path\n",
     CONTEXT_TEST),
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
     "            read = _read_or_dropped(doc, source=named_by, name=g, open_at=g, trace=trace,\n"
     "                                    layer=named_by)\n",
     "            read = _read(doc, source=named_by, name=g, open_at=g)\n",
     UTF8_TEST),
    ("a non-UTF-8 replacement is traced as missing instead of unreadable", CONTEXT,
     "                    _dropped(trace, layer, substitute, UNREADABLE, _not_utf8(substitute, "
     "exc))\n",
     "                    _dropped(trace, layer, substitute, MISSING, substitute)\n",
     UTF8_TEST),
    ("the doctor's sizing reads a non-UTF-8 constraint and crashes", CONTEXT,
     "            constraints.append(p.read_text(encoding=\"utf-8-sig\")[:_MAX_DOC_CHARS])\n"
     "        except UnicodeDecodeError:\n",
     "            constraints.append(p.read_text(encoding=\"utf-8-sig\")[:_MAX_DOC_CHARS])\n"
     "        except LookupError:\n",
     UTF8_TEST),
]
