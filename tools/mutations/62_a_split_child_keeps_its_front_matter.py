"""A card the pre-flight sizer splits keeps its front matter in every child (#62).

Claims, each held by a test in TEST:

  · each child is written with the parent's `base_branch`, `belongs_to` and `relevant_docs`;
  · each child waits for what the parent waited for (`depends_on`);
  · a later child waits for the earlier ones too, beside the parent's dependencies;
  · a fence larger than the limit leaves the carried block out;
  · the fence counts toward the tracker's limit;
  · a dependency written bare is one dependency;
  · any other front-matter key the parent has is kept as written;
  · a parent with no front matter gives children with none.
"""

TEST = "tests/test_a_card_the_sizer_splits_keeps_its_front_matter.py"
ACT = "beeverforge/runtime/temporal/activities.py"
PARSE = "beeverforge/adapters/tracker/parse.py"

MUTATIONS = [
    ("the split writes no front matter again", ACT,
     "front=front, after=list(refs)))",
     "front=None, after=list(refs)))"),

    ("the parent's front matter is read as empty", PARSE,
     "    fm, _md = _split_front_matter(body or \"\")\n    return fm\n",
     "    return {}\n"),

    ("only the base branch is written", ACT,
     "yaml_io.dump(front, default_flow_style",
     "yaml_io.dump({k: v for k, v in front.items() if k == 'base_branch'}, default_flow_style"),

    ("the dependencies are dropped from the fence", ACT,
     "yaml_io.dump(front, default_flow_style",
     "yaml_io.dump({k: v for k, v in front.items() if k != 'depends_on'}, default_flow_style"),

    # RE-PINNED 2026-12-10 (#1025): the merge is the Tech Lead's decision on the child now
    ("the split's own ordering is not merged", ACT,
     "        front[\"depends_on\"] = list(dict.fromkeys([*theirs, *(after or [])]))",
     "        front[\"depends_on\"] = list(dict.fromkeys([*theirs]))"),

    ("the ordering replaces the parent's dependencies", ACT,
     "        front[\"depends_on\"] = list(dict.fromkeys([*theirs, *(after or [])]))",
     "        front[\"depends_on\"] = list(dict.fromkeys([*(after or [])] or [*theirs]))"),

    ("keys the parser does not read are dropped", ACT,
     "yaml_io.dump(front, default_flow_style",
     "yaml_io.dump({k: v for k, v in front.items() if k in ('base_branch', 'belongs_to', "
     "'depends_on', 'relevant_docs')}, default_flow_style"),

    # RE-PINNED 2026-12-10 (#1025): a parent with no fence now gives each child a fence carrying
    # the Tech Lead's decision and nothing else; the cut is the child left undecided again
    ("a child of a parent with no fence is written undecided", ACT,
     "    if front is not None:\n        from beeverforge.contracts.ticket import (",
     "    if front:\n        from beeverforge.contracts.ticket import ("),

    ("the fence is not counted toward the limit", ACT,
     "        limit = max(limit - len(fence), 0)\n",
     ""),

    ("a dependency written bare is split into its characters", ACT,
     "        theirs = [theirs] if isinstance(theirs, str) else list(theirs)\n",
     "        theirs = list(theirs)\n"),
]
