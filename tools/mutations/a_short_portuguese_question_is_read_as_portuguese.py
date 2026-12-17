"""A short Portuguese question made of loanwords and common words is read as Portuguese, and a
short English one never is.

THE CHECK: `spoken.read` and `spoken.speaking` on sixteen short questions per language.
"""

TEST = "tests/test_a_person_reads_each_platform_line_once_in_their_language.py"
SPOKEN = "beeverforge/language/spoken.py"

MUTATIONS = [
    ("a verb's past tense is no evidence", SPOKEN,
     "    score[\"pt\"] += sum(1 for w in words if w not in _NOT_A_PAST and _PAST.match(w))\n",
     "    score[\"pt\"] += 0\n"),
    ("the article at the head of a sentence is no evidence", SPOKEN,
     "    score[\"pt\"] += _articles(text) + len(_THE_HEAD.findall(text.strip()))\n",
     "    score[\"pt\"] += _articles(text)\n"),
    ("the plural past is no evidence", SPOKEN,
     "(?:aram|eram|iram))$\"",
     "(?:aram))$\""),
    ("a noun that ends in ou is a Portuguese verb", SPOKEN,
     "    score[\"pt\"] += sum(1 for w in words if w not in _NOT_A_PAST and _PAST.match(w))\n",
     "    score[\"pt\"] += sum(1 for w in words if _PAST.match(w))\n"),
    ("Spanish's o sea is the Portuguese article", SPOKEN,
     "(?:^|[.!?]\\s+)o\\s+(?!sea\\b)(?=",
     "(?:^|[.!?]\\s+)o\\s+(?=")  ,
    ("two Portuguese words of a question are no claim", SPOKEN,
     "        primeira porquê cadê\"\"\".split()),\n",
     "        primeira\"\"\".split()),\n"),
]
