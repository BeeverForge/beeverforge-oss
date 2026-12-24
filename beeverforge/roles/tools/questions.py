"""The tool `questions` of the product role (ADR-0067): what the role reads of it, what it does,
whether it is done at once or shown first (`door.KINDS`), and its code."""

from __future__ import annotations

from beeverforge.roles.open_questions import answer_open_question, keep_question
from beeverforge.roles.tool import NUMBER, TEXT, TEXTS, YES_OR_NO, Tool, arguments, said  # noqa: F401

PARTS = (
    Tool("keep_question",
         "Keep a question you are asking them that only they can decide and that is not the yes to "
         "a proposal: it is told to you until they answer, and they are reminded of it.",
         arguments({"question": said(TEXT, "the question, as they will read it")},
                   ["question"]), keep_question, writes=True),
    Tool("answer_open_question",
         "Give the platform a person's answer to a question it asked them: the open ones are told "
         "to you with each message, by id, with what each answer does. Do it in the turn their "
         "message answers one. For a question the tech lead asked about a card, say in "
         "`goes_on` whether what they said means the card goes on: only then is it queued.",
         arguments({"id": said(TEXT, "the question's id, Q-..."),
                    "answer": said(TEXT, "`yes` or `no`; for a question that takes words, the "
                                         "answer, copied from their message"),
                    "goes_on": said(YES_OR_NO, "true only when what they said means the card "
                                               "goes on and is built; a no, a doubt or a "
                                               "condition is false")},
                   ["id", "answer"]), answer_open_question, writes=True),
)

#: What the role reads of it: its name, what it is for, and for each `do` the tool it calls
#: and what it says. The first word of each is how a product owner thinks of it.
GROUP = ('questions', 'Questions to the person.', {
    'keep': ('keep_question', 'keep a question only they can decide, and remind them'),
    'answer': ('answer_open_question', 'give the platform their answer to a question it asked'),
})
