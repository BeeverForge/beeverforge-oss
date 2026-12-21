"""#1298: `docs/reference/limits.md` lists the bounds, and a new cut arrives with a name.

    python tools/mutate.py tools/mutations/1298_a_bound_that_cuts_has_a_name_and_a_row.py

Two promises. The page is true: its rows name constants that exist, with the value the code has. And
a text cut at a bare number past 300 characters is stopped, while a log line, a quoted line, a short
id and a page of a longer read are not.
"""

from pathlib import Path

TEST = "tests/test_a_bound_that_cuts_has_a_name_and_a_row.py"
PAGE = "docs/reference/limits.md"
RULE = "beeverforge/orchestrator/size_rule.py"
COMMENTS = "beeverforge/techlead/comments.py"

#: Two of the page's lists, whole: more than one in ten of the named cuts.
_PAGE = (Path(__file__).resolve().parents[2] / PAGE).read_text(encoding="utf-8")
TWO_LISTS = _PAGE[_PAGE.index("- **What a word, a line"):_PAGE.index("- **A page of a read that")]

MUTATIONS = [
    ("a default changes and the page still gives the old one", RULE,
     "_MAX_RULE_CHARS = 4000\n", "_MAX_RULE_CHARS = 8000\n"),

    ("a bound is renamed and its row names nothing", COMMENTS,
     "QUOTED = 1500\n", "QUOTED_AT_MOST = QUOTED = 1500\n"),

    ("a named cut becomes a bare number again", RULE,
     "first_of(text, _MAX_RULE_CHARS,", "first_of(text, 4000,"),

    ("a new unnamed cut keeps the END of a text, which is a cut too", RULE,
     "text = doc.read_text(encoding=\"utf-8-sig\").strip()\n",
     "text = doc.read_text(encoding=\"utf-8-sig\").strip()[-4000:]\n"),

    ("a row gives a value the code does not have", PAGE,
     "| `orchestrator/size_rule.py::_MAX_RULE_CHARS` | `4000` |",
     "| `orchestrator/size_rule.py::_MAX_RULE_CHARS` | `5000` |"),

    ("a row says nothing of who is told", PAGE,
     "says the rest binds too | `said` |",
     "says the rest binds too | `perhaps` |"),

    ("a row is written another way, so nothing would check it", PAGE,
     "| `orchestrator/size_rule.py::_MAX_RULE_CHARS` | `4000` |",
     "| `orchestrator/size_rule.py::_MAX_RULE_CHARS` | 4000 |"),

    ("a measurement is owed for a bound that does not exist", PAGE,
     "| `techlead/comments.py::QUOTED` | how long", "| `techlead/comments.py::CITED` | how long"),

    ("a cut is listed as unnamed when the code no longer writes it", PAGE,
     "| `ci_log[-6000:]` |", "| `ci_log[-7000:]` |"),

    ("the page loses two whole lists of named cuts", PAGE, TWO_LISTS, ""),

    ("the guard forgets a cut that keeps the end", TEST,
     "            if max(first, last) > SHORT:\n", "            if first > SHORT:\n"),

    ("a log line counts as a cut, and the guard cries wolf", TEST,
     "        if isinstance(node, ast.Slice) and not logged:\n",
     "        if isinstance(node, ast.Slice):\n"),

    ("a catalogue counts as a logger, because its name holds the word", TEST,
     'r"\\b_?log(ger|ging)?$|', 'r"_?log(ger|ging)?$|'),

    ("a page of a longer read counts as a cut", TEST,
     "            first = _number(node.upper) if node.lower is None else 0\n",
     "            first = _number(node.upper)\n"),

    ("a length compared to a name is no named cut", TEST,
     'isinstance(node, ast.Compare) and "len(" in ast.unparse(node)) or (',
     'isinstance(node, ast.Compare) and "size(" in ast.unparse(node)) or ('),
]
