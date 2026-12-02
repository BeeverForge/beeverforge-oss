"""#631, proven by breaking it — a tree the worktree box made under another root is named as the
platform's when it holds a card's branch.

THE CLAIMS:

  1. **The marker is read**: a tree whose admin directory carries `beeverforge-job` is the
     platform's, whatever root it was added under.
  2. **What is read is used**: the answer reaches the sentence.
  3. **A marker that cannot be read is never the platform's**: an admin directory the box cannot
     list names a person's tree.

The guard under test is the TEST below, whose git is real.
"""

TEST = "tests/test_a_tree_the_box_made_under_another_root_is_named_as_the_platforms.py"

BOX = "beeverforge/adapters/sandbox/worktree.py"
TREES = "beeverforge/adapters/gitworktrees.py"

MUTATIONS = [
    ("the marker is not read: no tree is the platform's", BOX,
     "    return admin is not None and gitworktrees.carries_job_marker(admin)",
     "    return False", TEST),

    ("the marker is read but ignored: the sentence is built as for a person's tree", BOX,
     "                    made_by_box=_made_by_box(tree)),",
     "                    made_by_box=False),", TEST),

    ("an unreadable admin directory is read as the platform's", TREES,
     "    except OSError:\n        return False\n\n\ndef live_job_marks(",
     "    except OSError:\n        return True\n\n\ndef live_job_marks(", TEST),
]
