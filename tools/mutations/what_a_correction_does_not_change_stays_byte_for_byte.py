"""What a correction of a card does not change is written back byte for byte: a writer changes
the part it writes and the seam beside it, never the card's other bytes nor its ending."""

TEST = "tests/test_what_a_correction_does_not_change_stays_byte_for_byte.py"
MODULE = "beeverforge/product/module.py"
AUTHORING = "beeverforge/product/authoring.py"

MUTATIONS = [
    ("a replaced section ends the card with one newline of its own", MODULE,
     "                out.append(section + block[len(block.rstrip()):])\n",
     "                out.append(section + \"\\n\\n\")\n"),
    ("an added section drops the card's own ending", MODULE,
     "    return stem + \"\\n\\n\" + section + text[len(stem):]\n",
     "    return stem + \"\\n\\n\" + section + \"\\n\"\n"),
    ("taking a section out squeezes the blank lines of the whole card", MODULE,
     "    if found[-1].end() == len(text):\n        last = found[-1].group(0)\n",
     "    kept = re.sub(r\"\\n{3,}\", \"\\n\\n\", kept)\n"
     "    if found[-1].end() == len(text):\n        last = found[-1].group(0)\n"),
    ("writing what a card waits for turns its line endings into Unix ones", AUTHORING,
     "    text = body or \"\"\n    front: dict = {}\n",
     "    text = (body or \"\").replace(\"\\r\\n\", \"\\n\")\n    front: dict = {}\n"),
]
