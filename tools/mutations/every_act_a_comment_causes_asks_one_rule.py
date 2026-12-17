"""Every act a comment on a card can cause is asked of one permission rule first.

THE CHECK: an instruction on a held card, by somebody who may not start work, queues nothing and
says who may; each act of a comment's world is reached through the one door (`World.act`), which
asks the one rule (`World.may`) with the act's name, and a refusal changes nothing.
"""

TEST = "tests/test_every_act_a_comment_causes_asks_one_rule.py"
COMMENTS = "beeverforge/techlead/comments.py"

MUTATIONS = [
    ("the door does not ask the rule", COMMENTS,
     "        who = self.may(pending, act)\n        if who:\n",
     "        who = \"\"\n        if who:\n"),
    ("a held card's instruction is queued whoever wrote it", COMMENTS,
     "            if queued.refused:\n                return Reply(",
     "            if False:\n                return Reply("),
    ("a world with no rule lets every act through", COMMENTS,
     "    may: Callable[[Pending, str], str] = lambda pending, act: _NOBODY\n",
     "    may: Callable[[Pending, str], str] = lambda pending, act: \"\"\n"),
    ("an act the rule does not name is anybody's", COMMENTS,
     "        # AN ACT THIS RULE DOES NOT NAME IS NOBODY'S: a new one is added here, or it is "
     "refused\n        return _operators_named(project, language)\n",
     "        return \"\"\n"),
    ("stopped work goes back to work on a requester's word", COMMENTS,
     "            return \"\" if module().may_resume_parked(person, vouched=vouched) else (\n",
     "            return \"\" if module().may_send_back(pending.card, person, vouched=vouched) "
     "else (\n"),
]
