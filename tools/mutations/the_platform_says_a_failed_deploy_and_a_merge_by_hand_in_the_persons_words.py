"""The platform's deploy and merge lines: the path once, the outcome in the person's language,
the merge said once with who and by hand."""

TEST = "tests/test_the_platform_says_a_failed_deploy_and_a_merge_by_hand_in_the_persons_words.py"
BASE = "beeverforge/adapters/forge/base.py"
STORY = "beeverforge/lifecycle/story.py"
COMMENTS = "beeverforge/techlead/comments.py"
EVIDENCE = "beeverforge/runtime/failure_evidence.py"
ADO = "beeverforge/adapters/forge/azure_devops.py"

MUTATIONS = [
    ("a repeated segment is kept", BASE,
     "        if part and part not in seen:\n",
     "        if part:\n"),
    ("the Azure timeline's path is not cleaned", ADO,
     "        stage = stage_path(\" / \".join(n for n in reversed(names) if n))\n",
     "        stage = \" / \".join(n for n in reversed(names) if n)\n"),
    ("a recorded path is read as it was written", EVIDENCE,
     "    return Evidence(what=stage_path(deploy.get(\"stage\")),\n",
     "    return Evidence(what=str(deploy.get(\"stage\") or \"\"),\n"),
    ("the pipeline's own word is printed", STORY,
     "    word = words.get(f\"deploy.status.{status}\") or words[\"deploy.status.\"]\n",
     "    word = status or words[\"deploy.status.\"]\n"),
    ("the Portuguese deploy outcome is English", STORY,
     "        \"deploy.status.failure\": \"falhou\",\n",
     "        \"deploy.status.failure\": \"failure\",\n"),
    ("the Portuguese merge is a half-translated word", STORY,
     "        \"merged.by\": \"A mudança foi integrada por {by}, à mão.\",\n",
     "        \"merged.by\": \"Mergeado por {by}.\",\n"),
    ("the merge line does not say by hand", STORY,
     "        \"merged.by\": \"Merged by {by}, by hand.\",\n",
     "        \"merged.by\": \"Merged by {by}.\",\n"),
    ("the Tech Lead's own sentence about the merge stays", COMMENTS,
     "        text = board_claims.without_the_merge(text)\n",
     "        pass\n"),
    ("a merge line is not recognised", STORY,
     "    return text == words[\"merged\"]"
     " or text.startswith(words[\"merged.by\"].split(\"{by}\")[0])\n",
     "    return False\n"),
]
