"""A file sent while a proposal waits for confirmation reaches the answer (#876).

The claims, each held by a test this plan cuts under:

  - a read of the turn's files is reused only for the same conversation and the same files: a read
    the judge of a pending proposal made before the engine handed the module either never stands
    for the answer's — the message's own files, and the conversation's earlier ones;
  - the same conversation with the message's files is read again, as the message's own, not as
    the earlier read that held the same file as one sent before;
  - and for the same conversation and files it is still read ONCE, counted, for the pack and the
    role.
"""

TEST = "tests/test_a_file_sent_while_a_proposal_waits_reaches_the_answer.py"
MODULE = "beeverforge/product/module.py"

MUTATIONS = [
    ("the first read of the module stands for every later one, whatever it read (the defect)",
     MODULE,
     '    if "_attached_read" in vars(module) and vars(module).get("_attached_for") == asked:\n',
     '    if "_attached_read" in vars(module):\n'),

    ("a read is reused across the message's files, for its conversation alone", MODULE,
     "    asked = (conversation, tuple(str(f.get(\"id\", \"\")) for f in files "
     "if isinstance(f, dict)))\n",
     "    asked = (conversation, ())\n"),

    ("a read is reused across conversations, for its files alone", MODULE,
     "    asked = (conversation, tuple(",
     "    asked = (\"\", tuple("),

    ("what a read was for is never kept, so every pass reads the store again", MODULE,
     "    module._attached_for = asked\n",
     ""),
]
