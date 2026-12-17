"""What the platform would refuse is said before the person is asked to confirm, proven by breaking
it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/what_can_be_refused_is_refused_before_the_yes.py

The claims, each a row:
  1. a card that records a decision is not the requirement's work; one that changes code is;
  2. each act's own refusals are asked before the question;
  3. only a decision is said early: a board that cannot be read refuses nothing before the yes;
  4. the write still asks.
"""

TEST = "tests/test_what_can_be_refused_is_refused_before_the_yes.py"
MODULE = "beeverforge/product/module.py"
ENGINE = "beeverforge/product/engine.py"
DELIVERY = "beeverforge/product/delivery.py"
SAID = f"{TEST}::test_what_the_write_would_refuse_is_said_and_nothing_is_staged"


def _site(entry: str, label: str, target: str = SAID):
    """One staging site that stops asking."""
    return (label, ENGINE, f"refused = _refused_before(project, module, {entry}, lang)",
            "refused = \"\"", target)


MUTATIONS = [
    ("TODAY'S RUN: a design record is held as its requirement's work", MODULE,
     "        if self._records_a_decision(name, described, card):\n            return None\n", "",
     f"{TEST}::test_the_record_of_a_requirements_decision_is_proposed_and_opened"),
    ("a record that also changes code is not the requirement's work", DELIVERY,
     "    return asked and not _code_signs(card, \"\")\n", "    return asked\n",
     f"{TEST}::test_what_records_a_decision_and_what_only_mentions_one"),
    ("a requested card is asked of the person before its refusal", ENGINE,
     "    refused = _refused_before(project, ex.module, {\"kind\": \"ticket\", **card}, lang)\n",
     "    refused = \"\"\n",
     f"{TEST}::test_the_requirements_own_work_is_refused_before_the_question"),
    _site("{**entry, \"kind\": \"close\"}", "a close is asked before its refusal"),
    _site("{**entry, \"kind\": \"waits\"}", "a wait is asked before its refusal"),
    _site("{\"kind\": \"refine\", \"number\": number}", "criteria are asked before their refusal"),
    _site("{\"kind\": \"align\", \"number\": number}", "an alignment is asked before its refusal"),
    _site("{\"kind\": \"instruct\", \"number\": number}",
          "an instruction is asked before its refusal"),
    _site("{**entry, \"kind\": intent}", "a batch holds a card its write would refuse",
          f"{TEST}::test_a_batch_leaves_out_the_card_its_write_would_refuse"),
    ("a card being built is offered a place in the queue", "beeverforge/product/queueing.py",
     "        if stage in (QUEUE, BACKLOG, \"\", *WAITING_ON_A_PERSON_KEYS):\n", "        if True:\n",
     SAID),
    ("a failure to read the board is said as a refusal", MODULE,
     "        if found is None or not (found.refusal or found.existed):\n",
     "        if found is None:\n",
     f"{TEST}::test_a_board_that_cannot_be_read_refuses_nothing_before_the_yes"),
    ("the write no longer asks: the question's answer stands for it", MODULE,
     "        refusal, survivor = self._what_a_close_meets(number, in_favour_of, language=lang)\n"
     "        if refusal is not None:\n            return refusal\n",
     "        _refusal, survivor = self._what_a_close_meets(number, in_favour_of, language=lang)\n",
     f"{TEST}::test_a_card_closed_between_the_question_and_the_yes_is_still_refused_at_the_write"),
    ("an act loses its check and nobody says why", MODULE,
     "                     \"instruct\": \"_an_instruction_staged\"}\n", "                     }\n",
     f"{TEST}::test_every_act_a_yes_performs_is_asked_before_or_said_why_not"),
]
