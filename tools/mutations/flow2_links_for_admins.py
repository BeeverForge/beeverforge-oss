"""The PO may give a product admin or an engineer the link to a card's pull request and, when the
facts hold it, to the pipeline run that failed; a client is never offered either (PBI 76566).

Run:  .venv/bin/python tools/mutate.py tools/mutations/flow2_links_for_admins.py

The claims:

  · the per-speaker prompt block of an ADMIN and of an ENGINEER carries the sentence that allows
    those two links, each of them (the pull request's, the failed pipeline run's);
  · the block of a CLIENT, and of nobody else, goes without it: the rule that code links never
    reach the channel still holds for the people who are not asked to operate anything.
"""

TEST = ("tests/test_the_speaker_and_the_reply.py::"
        "test_an_admin_or_an_engineer_may_be_given_the_pull_request_and_pipeline_links_a_client_never_is")
SPEAKER = "beeverforge/product/speaker.py"

MUTATIONS = [
    ("THE DEFECT ITSELF: the sentence is never added, so the PO refuses an admin the link", SPEAKER,
     "    if speaker.role in (ADMIN, ENGINEER):\n        said += _LINKS\n",
     "    if False:\n        said += _LINKS\n"),
    ("an engineer is left without it", SPEAKER,
     "    if speaker.role in (ADMIN, ENGINEER):\n",
     "    if speaker.role in (ADMIN,):\n"),
    ("an admin is left without it", SPEAKER,
     "    if speaker.role in (ADMIN, ENGINEER):\n",
     "    if speaker.role in (ENGINEER,):\n"),
    ("a client is given it too", SPEAKER,
     "    if speaker.role in (ADMIN, ENGINEER):\n",
     "    if True:\n"),
    ("the sentence no longer allows the pull request's link", SPEAKER,
     "you may give the \"\n          \"link to the card's pull request and, when",
     "you may give the \"\n          \"address of the card's change and, when"),
    ("the sentence no longer allows the failed pipeline run's link", SPEAKER,
     "when the facts hold it, the link to the pipeline \"\n          \"run that failed, as a plain link;",
     "when the facts hold it, the \"\n          \"build that failed, as a plain link;"),
]
