"""#79, proven by breaking it — the box's path is keyed by the repository as well as the branch.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/79_two_repositories_with_one_branch_name_get_two_worktree_paths.py

THE CLAIMS, each held by a row:
  1. **The repository is in the path**: with no key, two repositories on one root meet at one path.
  2. **The key is distinct for two repositories of one name**: the directory name alone is not it.
  3. **The key is stable for one repository**: prepared twice, the same path.
  4. **`prepare` goes through `tree_path`**, and 5. **`prepare_tip` does**.
  6. **The mark sits beside the tree it proves**, in the repository's own directory.
  7. **A tree an earlier version left at `root / <branch>` is not at the new path**, so it is
     neither removed nor adopted (the key never answers the old path).
"""

TEST = "tests/test_two_repositories_with_one_branch_name_get_two_worktree_paths.py"

BOX = "beeverforge/adapters/sandbox/worktree.py"

MUTATIONS = [
    ("M1 the path carries no repository key", BOX,
     "    return Path(root) / _repository_key(repo_path) / branch.replace(\"/\", \"-\")",
     "    return Path(root) / branch.replace(\"/\", \"-\")"),
    ("M2 the key is the directory's name alone", BOX,
     "    return f\"{name}-{hashlib.sha256(os.fsencode(where)).hexdigest()[:16]}\"",
     "    return name"),
    ("M3 the key is different every time it is asked", BOX,
     "    return f\"{name}-{hashlib.sha256(os.fsencode(where)).hexdigest()[:16]}\"",
     "    return f\"{name}-{os.urandom(8).hex()}\""),
    ("M4 prepare derives the path from the branch itself", BOX,
     "        wt = tree_path(self.root, repo_path, branch)\n",
     "        wt = self.root / branch.replace(\"/\", \"-\")\n"),
    ("M5 prepare_tip derives the path from the branch itself", BOX,
     "        tip = tree_path(self.root, repo_path, branch)\n",
     "        tip = self.root / branch.replace(\"/\", \"-\")\n"),
    ("M6 the mark is written in the root, not beside its tree", BOX,
     "    return wt.parent / f\".{wt.name}.adding\"",
     "    return wt.parent.parent / f\".{wt.name}.adding\""),
    ("M7 the key is empty, so the new path is the old one", BOX,
     "    return f\"{name}-{hashlib.sha256(os.fsencode(where)).hexdigest()[:16]}\"",
     "    return \"\"",
     f"{TEST}::test_a_tree_at_the_old_path_is_left_and_not_adopted"),
]
