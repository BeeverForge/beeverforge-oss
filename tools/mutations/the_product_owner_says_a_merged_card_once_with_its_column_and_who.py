"""The product owner's answer about a merged card says, once, its column, who merged it and that it
was by hand; the model's own sentence about the merge is dropped under the platform's line."""

TEST = "tests/test_the_product_owner_says_a_merged_card_once_with_its_column_and_who.py"
CLAIMS = "beeverforge/product/board_claims.py"
ENGINE = "beeverforge/product/engine.py"
STORY = "beeverforge/lifecycle/story.py"

MUTATIONS = [
    ("the model's sentence about the merge is kept", ENGINE,
     "            said = board_claims.without_the_merge(said)\n",
     "            pass\n"),
    ("the platform's line carries no column", CLAIMS,
     "        if not column:\n            return _say(\"state\"",
     "        if True:\n            return _say(\"state\""),
    ("the platform's line carries no person", CLAIMS,
     "        who = self.board.merged_by.get(ref, \"\")\n",
     "        who = \"\"\n"),
    ("a denial is dropped with the claim", CLAIMS,
     "if not (_MERGE_SAID.search(s) and \"?\" not in s and not _NOT_YET.search(s)",
     "if not (_MERGE_SAID.search(s) and \"?\" not in s"),
    ("a place asked is not said as the merge", CLAIMS,
     "            if board.kinds.get(card) == \"merged\":\n                lines.append",
     "            if False:\n                lines.append"),
    ("the Tech Lead's line says the account, not the name", STORY,
     "            who = merged_by_name(facts)\n",
     "            who = str(facts.get(\"merged_by\") or \"\").strip()\n"),
]
