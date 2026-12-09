"""The notes the factory writes on a card at the merge and at the deploy say, in plain words, what
happened, whether the change is live and who acts (#998).

Run:  .venv/bin/python tools/mutate.py tools/mutations/998_the_merge_and_deploy_notes_are_plain_language.py

The claims:

  · what a product owner reads of each note (everything before the operator's line) holds no
    backtick-quoted setting and none of "manifest", "chain to walk", "last stage", "environments:";
    that is said of all seven notes: nothing follows, the older watch, the merge held by its deploy,
    green, failed, never seen, delivered by hand;
  · the command that delivers a held card is for whoever runs the factory: it sits after the
    operator's introduction, while the plain part says the card moves to Done and that the change is
    not live.
"""

TEST = "tests/test_the_notes_on_a_merged_card_are_plain_language.py"
AM = "beeverforge/after_merge.py"

MUTATIONS = [
    ("THE DEFECT ITSELF: the note for a project that declares nothing quotes the setting and says "
     "'manifest' before the operator's line", AM,
     '    "Merged — the change is in the project\'s code and the factory\'s job on this card is done. "\n',
     '    "Merged — this project\'s manifest declares no `post_merge_deploy:`. "\n'),
    ("the older watching note speaks of a chain to walk", AM,
     "f\"to {cfg.timeout_minutes} minutes and will say here how it went.\")",
     "f\"to {cfg.timeout_minutes} minutes; there is no chain to walk.\")"),
    ("the note on a merge held by its deploy calls the deploy the last stage", AM,
     "f\"Merged, but not live yet: the project's pipeline ({cfg.workflow}) is putting the change \"\n",
     "f\"Merged, but not live yet: the project's pipeline ({cfg.workflow}) is the last stage of \"\n"),
    ("the note on a merge held by its deploy quotes the workflow as a setting", AM,
     "f\"Merged, but not live yet: the project's pipeline ({cfg.workflow}) is putting the change \"\n",
     "f\"Merged, but not live yet: the project's pipeline (`{cfg.workflow}`) is putting the change \"\n"),
    ("the green note says the change reached the last stage, not that it is live", AM,
     'is green{where}: the change is live and this card is Done."',
     'is green{where}: the change reached the last stage and this card is Done."'),
    ("the failed note puts the command in the plain part: the operator's line is gone", AM,
     "{OPERATOR}move the card to Done on the board",
     " Move the card to Done on the board"),
    ("the failed note no longer says the change is not live", AM,
     "the change is merged but not live, and nobody has been",
     "the change is merged but not delivered, and nobody has been"),
    ("the failed note no longer says that moving the card to Done tells whoever asked", AM,
     "moving this card to Done tells whoever asked for it.\"",
     "closing this card tells whoever asked for it.\""),
    ("the failed note no longer says who has to act", AM,
     "Someone who runs the project's pipeline needs to check it; ",
     ""),
    ("the by-hand note explains itself with the last stage the project declares", AM,
     "f\"{who} says the change is live, although the factory did not see the deploy go \"\n            f\"green. This card is Done.\")",
     "f\"{who} says the change is live, although the factory did not see the deploy go \"\n            f\"green: the last stage the manifest declares. This card is Done.\")"),
]
