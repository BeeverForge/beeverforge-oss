"""Every review says in the log which of the product's documents it was handed: how many, the ones
read, the ones unread with why, and the version of the context they were read at."""

TEST = "tests/test_the_documents_a_review_is_handed_are_logged.py"
MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    ("a review says nothing of its documents", MACHINE,
     "        _say_the_documents(review_input)\n",
     "        pass\n"),
    ("a document that could not be read is not named", MACHINE,
     "    unread = [f\"{d.path} ({' '.join(str(d.unread).split())[:160]})\"\n"
     "              for d in documents if d.unread]\n",
     "    unread = []\n"),
    ("the version of the context is not said", MACHINE,
     "             \"; \".join(unread), str(review_input.documents_at or \"\") or \"-\")\n",
     "             \"; \".join(unread), \"-\")\n"),
]
