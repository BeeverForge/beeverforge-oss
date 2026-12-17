"""A card of code and a record files its record on every road its pull request merges by — proven
by breaking it.

THE CLAIMS, each held by a named test:

  1. **A merge the forge refused, cleared and resumed, files the record.**
  2. **A merge made by hand files it before the card is settled Done**, and a filing that fails
     parks the job with the record kept.
  3. **Documents an earlier attempt held are not filed by a later attempt that wrote none.**
"""

TEST = "tests/test_the_documents_a_card_delivers_are_filed_by_its_job.py"
RESUMED = "tests/test_the_record_of_a_card_is_filed_when_its_merge_is_resumed.py"

WORKFLOW = "beeverforge/runtime/temporal/workflow.py"

MUTATIONS = [
    ("a refused merge, cleared and resumed, never files the record", WORKFLOW,
     "                elif (self._documents and result.state == JobState.MERGED\n",
     "                elif (False and result.state == JobState.MERGED\n", RESUMED),

    ("a merge made by hand never files the record", WORKFLOW,
     "            if self._documents and workflow.patched(_THE_RECORD_IS_FILED_WHICHEVER_ROAD_"
     "MERGES):\n                filed",
     "            if False and workflow.patched(_THE_RECORD_IS_FILED_WHICHEVER_ROAD_MERGES):\n"
     "                filed"),

    ("a filing that fails after a merge by hand settles the card Done", WORKFLOW,
     "                if filed.documents_unfiled:\n                    return filed\n",
     "                if False:\n                    return filed\n"),

    ("a park after a failed filing by hand is not kept as the result", WORKFLOW,
     # RE-PINNED 2026-12-14: a merge made outside goes on down the path after every merge too
     "                    if ended is not None:\n                        # merged: the path",
     "                    if ended is not None and not ended.documents_unfiled:\n"
     "                        # merged: the path"),

    ("documents an earlier attempt held are filed by a later one", WORKFLOW,
     "                    if result.documents or (\n                            "
     "self._documents and workflow.patched(\n"
     "                                _THE_RECORD_IS_FILED_WHICHEVER_ROAD_"
     "MERGES)):\n",
     "                    if result.documents:\n"),
]
