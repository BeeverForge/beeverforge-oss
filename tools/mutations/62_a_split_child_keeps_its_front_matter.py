"""A card the pre-flight sizer splits keeps its front matter in every child (#62).

Claims, each held by a test in TEST:

  · each child is written with the parent's `base_branch`, `belongs_to` and `relevant_docs`;
  · each child waits for what the parent waited for (`depends_on`);
  · any other front-matter key the parent has is kept as written;
  · a parent with no front matter gives children with none.
"""

TEST = "tests/test_a_card_the_sizer_splits_keeps_its_front_matter.py"
ACT = "beeverforge/runtime/temporal/activities.py"
PARSE = "beeverforge/adapters/tracker/parse.py"

MUTATIONS = [
    ("the split writes no front matter again", ACT,
     "                                          front=front))",
     "                                          front=None))"),

    ("the parent's front matter is read as empty", PARSE,
     "    fm, _md = _split_front_matter(body or \"\")\n    return fm\n",
     "    return {}\n"),

    ("only the base branch is written", ACT,
     "yaml_io.dump(front, default_flow_style",
     "yaml_io.dump({k: v for k, v in front.items() if k == 'base_branch'}, default_flow_style"),

    ("the dependencies are dropped from the fence", ACT,
     "yaml_io.dump(front, default_flow_style",
     "yaml_io.dump({k: v for k, v in front.items() if k != 'depends_on'}, default_flow_style"),

    ("keys the parser does not read are dropped", ACT,
     "yaml_io.dump(front, default_flow_style",
     "yaml_io.dump({k: v for k, v in front.items() if k in ('base_branch', 'belongs_to', "
     "'depends_on', 'relevant_docs')}, default_flow_style"),

    ("an empty fence is written for a parent with none", ACT,
     "    if front:\n        fence =",
     "    if True:\n        fence ="),
]
