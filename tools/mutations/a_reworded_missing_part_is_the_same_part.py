"""A recorded missing part and the same part in a person's words are one part.

THE CHECK: `lacking.rewordings` pairs a title with the recorded part it rewords; the preview, the
ledger (`unfiled.name`, `_of_the_loops`) and the waiting cards (`_parts_missing`) follow the part by
its key and not by its words.
"""

TEST = "tests/test_a_reworded_missing_part_is_the_same_part.py"

MUTATIONS = [
    ("a reworded title is a part of its own in the preview", "beeverforge/product/lacking.py",
     "    for said, was in again.items():\n", "    for said, was in {}.items():\n"),
    ("a title that is another part is taken for a rewording",
     "beeverforge/product/lacking.py", "SAME_PART = 0.6\n", "SAME_PART = 0.0\n"),
    ("a rewording needs no likeness at all", "beeverforge/product/lacking.py",
     "SAME_PART = 0.6\n", "SAME_PART = 5.0\n"),
    ("the requirement's id counts as a word of the part", "beeverforge/product/lacking.py",
     "    return {w[:_STEM] for w in words if not _ID.match(w)} - set(ignore)\n",
     "    return {w[:_STEM] for w in words} - set(ignore)\n"),
    ("the words of the requirement's title count as the part's", "beeverforge/product/lacking.py",
     "    return {w[:_STEM] for w in words if not _ID.match(w)} - set(ignore)\n",
     "    return {w[:_STEM] for w in words if not _ID.match(w)}\n"),
    ("a title with one word of its own is somebody's rewording", "beeverforge/product/lacking.py",
     "    if len(a) < OWN_WORDS or len(b) < OWN_WORDS:\n", "    if not a or not b:\n"),
    ("a merge is said to nobody in the question", "beeverforge/product/voice.py",
     "                                              if part in was else \"\") for part in parts)),",
     "                                              if False else \"\") for part in parts)),"),
    ("a merge is said to nobody in what became of the part", "beeverforge/product/unfiled.py",
     "            breakdown_said(\"reworded\", was=o[\"was\"], language=language) if o.get(\"was\") else \"\"),",
     "            \"\"),"),
    ("naming a part in other words writes a second part", "beeverforge/product/unfiled.py",
     "    again = _rewordings_of_the_recorded(project, number, titles)\n",
     "    again = {}\n"),
    ("the record merges two entries by their exact words only", "beeverforge/product/unfiled.py",
     "    return bool(ours & theirs)\n", "    return as_titled(one.get('front', '')) == "
     "as_titled(other.get('front', ''))\n"),
    ("the cards that wait on the first wording lose the part", "beeverforge/product/module.py",
     "                out[unfiled.key_of(kept)] = (kept[\"front\"], why, ())\n",
     "                out[as_titled(kept[\"front\"])] = (kept[\"front\"], why, ())\n"),
    ("an outcome forgets the key of its part", "beeverforge/product/unfiled.py",
     "                                               **_identity(entry),\n",
     "                                               \n"),
]
