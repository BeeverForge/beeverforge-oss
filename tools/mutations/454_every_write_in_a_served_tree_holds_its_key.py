"""#454, proven by breaking it: nothing is written in a served cache tree while a sync may swap it.

The guard is `tests/test_every_write_in_a_served_tree_holds_its_key.py`; the add and the mark of a
fresh job and of a review are held by `91_a_worktree_added_while_a_sync_stages_keeps_its_git.py`.
"""

TEST = "tests/test_every_write_in_a_served_tree_holds_its_key.py"

BOX = "beeverforge/adapters/sandbox/worktree.py"
VIEWS = "beeverforge/product/workspace.py"

_LOCKED = ("        with _cache_key_held(repo_path):\n"
           "            self._origin = _origin_of(repo_path)\n")
_PLACED = ("                why = _place(src, dest)\n"
           "                if not why and hold is not None:\n"
           "                    hold(dest)\n")

MUTATIONS = [
    ("a resume fetches and adds without the key's lock", BOX,
     _LOCKED, _LOCKED.replace("with _cache_key_held(repo_path)", "if True"),
     f"{TEST}::test_a_resume_raced_by_a_sync_starts_from_its_branch"),
    ("a rerun deletes the branch and the old tree without the key's lock", BOX,
     _LOCKED, _LOCKED.replace("with _cache_key_held(repo_path)", "if True"),
     f"{TEST}::test_prepare_holds_the_key_at_every_write_it_makes"),
    ("a product view is added without the key's lock", VIEWS,
     "            with _cache_key_held(src):\n", "            if True:\n",
     f"{TEST}::test_a_product_view_raced_by_a_sync_keeps_its_git"),
    ("a product view is marked after the key is let go", VIEWS,
     _PLACED,
     _PLACED.replace("                if", "            if").replace("                    hold(",
                                                                    "                hold("),
     f"{TEST}::test_a_product_view_is_held_before_the_key_is_let_go"),
    ("a key that is never let go costs the product turn its whole view", VIEWS,
     "        except RuntimeError as exc:\n            log.warning(\"product: %s\", exc)\n",
     "        except KeyError as exc:\n            log.warning(\"product: %s\", exc)\n",
     f"{TEST}::test_a_key_that_is_never_let_go_costs_that_source_alone_and_leaves_nothing"),
]
