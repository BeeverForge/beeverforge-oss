"""The requirements row says whether each requirement still holds, proven by breaking it (#1119).

TWO CLAIMS:

  1. **The row carries the verdict.** `live` on every row, so a surface splitting what is valid
     today from its History does not copy the rule with the status words.
  2. **It is the corpus's own verdict.** `Requirement.is_live`, never a second reading of the
     status or of `superseded_by`: a file that says `superseded` and names nothing is not live.

The guard under test is
`tests/test_the_requirements_row_says_whether_a_requirement_still_holds.py`.
"""

TEST = "tests/test_the_requirements_row_says_whether_a_requirement_still_holds.py"

CATALOG = "beeverforge/actions/catalog.py"
CORPUS = "beeverforge/product/corpus.py"

MUTATIONS = [
    ("the row leaves the verdict out", CATALOG,
     '             "live": r.is_live,\n',
     ''),

    ("the row reads the verdict off `superseded_by`, so a replacement nobody named is live",
     CATALOG,
     '"live": r.is_live,',
     '"live": r.superseded_by is None and r.status != "dropped",'),

    ("the row reads the verdict off the status alone and forgets a drop", CATALOG,
     '"live": r.is_live,',
     '"live": r.status != "superseded",'),

    ("the row sends the status for a verdict", CATALOG,
     '"live": r.is_live,',
     '"live": r.status,'),

    ("the corpus holds a dropped requirement live, and the row repeats it", CORPUS,
     "        return self.status not in (SUPERSEDED, DROPPED)\n",
     "        return self.status != SUPERSEDED\n"),
]
