"""What the platform says to a person is in their language whole: no clause of another inside it.

THE CHECK: the reason a wait is refused is said by the voice in the person's language at every
door, and an open question is quoted only when its words say it is the person's language.
"""

TEST = "tests/test_a_refusal_and_a_question_are_said_in_the_persons_language.py"
VOICE = "beeverforge/product/voice.py"
WRITTEN = "beeverforge/product/waits_written.py"
MODULE = "beeverforge/product/module.py"

MUTATIONS = [
    ("the reason a wait is refused is said in English to everybody", VOICE,
     "    return _pick(_WAIT_CANNOT_BE, language)[kind].format(ref=why.ref, path=why.path)\n",
     "    return _pick(_WAIT_CANNOT_BE, \"en\")[kind].format(ref=why.ref, path=why.path)\n"),
    ("the shared rule fills its refusal with the rule's English clause", WRITTEN,
     "                                      detail=wait_cannot_be(bad, language=language)))\n",
     "                                      detail=bad))\n"),
    ("the proposal of a wait fills its refusal with the rule's English clause", MODULE,
     "            detail=correction_refused(\"dependency\", number=number, language=lang,\n"
     "                                      detail=wait_cannot_be(bad, language=lang)))\n",
     "            detail=correction_refused(\"dependency\", number=number, language=lang,\n"
     "                                      detail=bad))\n"),
    ("a question whose words cannot tell is quoted", VOICE,
     "    return written is not None and variant.spelled(written).partition(\"-\")[0] == base\n",
     "    return written is None or variant.spelled(written).partition(\"-\")[0] == base\n"),
]
