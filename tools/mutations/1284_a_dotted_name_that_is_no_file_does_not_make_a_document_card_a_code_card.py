r"""A dotted name that does not end as a file is no path, and a document written by a card of
code and a document is delivered.

THE CHECK: `delivery._PATH` reads a dotted name as a path only when it ends as one of
`FILE_ENDINGS` does, so a permission or a setting key in a record card's text does not make it a
code card; and a card of code and a document whose pass wrote only the document ends through
`JobRunner._nothing_to_commit`, which delivers the document as a document.
"""

TEST = "tests/test_a_document_card_is_delivered_into_the_context_repository.py"
PATHS = "tests/test_a_dotted_name_that_is_no_file_does_not_make_a_document_card_a_code_card.py"
HANDBACK = "tests/test_a_document_card_is_delivered_into_the_context_repository.py"
DELIVERY = "beeverforge/product/delivery.py"
MACHINE = "beeverforge/orchestrator/machine.py"

ANYTHING = r'\.[A-Za-z][A-Za-z0-9]{0,6}" + r")'

MUTATIONS = [
    ("a dotted name after a folder is a path whatever it ends in", DELIVERY,
     r'\." + _ENDING + r")\b"', ANYTHING + r'\b"', PATHS),
    ("a dotted name in backticks is a path whatever it ends in", DELIVERY,
     r'\." + _ENDING + r")`"', ANYTHING + r'`"', PATHS),
    ("a file ending written in capitals is no path", DELIVERY,
     r'r")`", re.IGNORECASE)', r'r")`")', PATHS),
    ("a .NET file's ending is no ending", DELIVERY,
     '"cs csproj fs fsproj vb vbproj sln sqlproj nuspec cshtml razor xaml resx props targets "',
     '"cs csproj fs fsproj vb vbproj sln sqlproj nuspec "', PATHS),
    ("an Elixir file's ending is no ending", DELIVERY,
     '"rb erb rake gemspec php pl pm lua r jl ex exs erl hs clj sql prisma "',
     '"rb erb rake gemspec php pl pm lua r jl erl hs clj sql prisma "', PATHS),
    ("a card of code and a document is never handed its document back", MACHINE,
     "        if decided is not None and decided.kind == BOTH:\n",
     "        if False:\n", HANDBACK),
    ("an outbox that cannot be carried is an empty pass", MACHINE,
     "            if documents or cannot:\n",
     "            if documents:\n", HANDBACK),
    ("the handed-back card is still delivered as code and a document", MACHINE,
     "                self._delivery = replace(decided, kind=DOCUMENTS)\n",
     "                self._delivery = replace(decided, kind=BOTH)\n", HANDBACK),
    ("a pass with no diff ends as an empty pass without looking at its outbox", MACHINE,
     "            if not diff.strip():\n"
     "                return self._nothing_to_commit(ticket, owner, ws, base, branch, lacking,\n"
     "                                               agent_result, account, passes, total_cost)\n",
     "            if not diff.strip():\n"
     "                return self._delivered_nothing(ticket, owner, branch, lacking,\n"
     "                                               final_text(agent_result))\n", HANDBACK),
    ("a resumed job's pass that wrote only the document is an empty pass", MACHINE,
     "            if self._started_from and self._unchanged(ws, base):   # only its workspace, "
     "mended\n"
     "                return self._nothing_to_commit(ticket, owner, ws, base, branch, lacking,\n"
     "                                               agent_result, account, passes, total_cost)\n",
     "            if self._started_from and self._unchanged(ws, base):   # only its workspace, "
     "mended\n"
     "                return self._delivered_nothing(ticket, owner, branch, lacking,\n"
     "                                               final_text(agent_result))\n", HANDBACK),
    ("the note does not say that no code was written", MACHINE,
     '                    delivered.note = ("no code was written for this card, only its '
     'document: "\n                                      + delivered.note)\n',
     "                    pass\n", HANDBACK),
    ("a name that ends like a file is read as no file", DELIVERY,
     '"config aspx ascx "', '"aspx ascx "', PATHS),
    ("an ending the old pattern took is lost", DELIVERY,
     '"sol vy sbt cabal wasm wat jar ', '"vy sbt cabal wasm wat jar ', PATHS),
]
