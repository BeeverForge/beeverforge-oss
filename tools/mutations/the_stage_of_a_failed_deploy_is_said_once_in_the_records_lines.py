"""The stage a deploy stopped at is said once in the record's lines, by the deploy line; the line
that says why gives the reason and not where.

THE CHECK: `story.key_lines` of a failed deploy, in every language of the catalogue.
"""

TEST = "tests/test_a_person_reads_each_platform_line_once_in_their_language.py"
STORY = "beeverforge/lifecycle/story.py"

MUTATIONS = [
    ("the reason line says the stage again", STORY,
     "                    line=evidence.line.rstrip(\".\"),\n",
     "                    line=evidence.what + \": \" + evidence.line.rstrip(\".\"),\n"),
    ("the deploy line leaves the stage out", STORY,
     "    return words[\"deploy\"].format(state=word + (words[\"deploy.at\"].format(stage=stage)\n",
     "    return words[\"deploy\"].format(state=word + (\"\".format(stage=stage)\n"),
    ("a deploy that names no stage has no reason line", STORY,
     "            if evidence.line:\n                lines.append(said[\"deploy.why\"]",
     "            if evidence.line and evidence.what:\n"
     "                lines.append(said[\"deploy.why\"]"),
    ("the Portuguese reason line is the English one", STORY,
     "        \"deploy.why\": \"Por que o deploy falhou: {line}. {do}\",\n",
     "        \"deploy.why\": \"Why the deploy failed: {line}. {do}\",\n"),
]
