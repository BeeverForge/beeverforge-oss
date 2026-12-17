"""Asked to file the evidence that a card's tests pass, the product owner files it as a document.

THE CHECK: `[[TESTES: <card>; arquivar]]` keeps the evidence as a file of the conversation and
stages the act that files any file of a conversation (`file`); on the yes it is filed into the
context repository and its path is said.
"""

TEST = "tests/test_the_evidence_of_a_cards_tests_is_filed_as_a_document_when_asked.py"
ROLE = "beeverforge/product/role.py"
ENGINE = "beeverforge/product/engine.py"
EVIDENCE = "beeverforge/runtime/test_evidence.py"

MUTATIONS = [
    ("the ask to file is never read off the marker", ROLE,
     "        if _TESTS_FILED_RE.search(said):\n",
     "        if False:\n"),
    ("the evidence is written under the reply and nothing is staged to file it", ENGINE,
     "    answer.gesture, answer.gesture_args = \"file\", {\"files\": \"; \".join(kept)}\n",
     "    pass\n"),
    ("the filing is staged over another act of the same reply", ENGINE,
     "    if _announced(answer) or getattr(answer, \"queue_acts\", None):\n",
     "    if False:\n"),
    ("evidence that could not be kept is not said", ENGINE,
     "        return test_evidence.say(\"not_kept\", ex.lang)\n",
     "        return \"\"\n"),
    ("the document carries the offer to run the pipeline", EVIDENCE,
     "    body = told(evidence, language=language, may_run=False, offering=False)\n",
     "    body = told(evidence, language=language, may_run=False)\n"),
    ("evidence shown in an earlier turn is not read again for a later filing", ENGINE,
     "            _the_evidence_again(project, conversation, here.missing, lang=lang)\n",
     "            pass\n"),
]
