"""#93, proven by breaking it: jobs that overlap on one repository cannot keep its cached checkout
at an old commit.

The guard is `tests/test_overlapping_jobs_never_hold_the_cache_at_an_old_commit.py`; that a held
tree is never swapped is `747_a_running_jobs_worktree_holds_the_cache.py`. The figures are measured
by `tools/measure_how_long_a_key_is_held.py`.
"""

TEST = "tests/test_overlapping_jobs_never_hold_the_cache_at_an_old_commit.py"

CACHE = "beeverforge/runtime/repo_cache.py"
EXPLAIN = "beeverforge/orchestrator/explain.py"

MUTATIONS = [
    ("a key has one served place, and overlapping jobs hold it", CACHE,
     "        places = served_places(self.root, project)\n",
     "        places = served_places(self.root, project)[:1]\n",
     f"{TEST}::test_with_two_jobs_always_running_every_new_one_gets_the_base_as_it_is"),
    ("with both held the older one is handed out", CACHE,
     "        return max(places, key=", "        return min(places, key=",
     f"{TEST}::test_with_a_job_on_each_place_the_newer_is_handed_out_and_the_other_drains"),
    ("a place keeps the master's own time, which says nothing of when it was published", CACHE,
     "        os.utime(stage)     # when", "        # when",
     f"{TEST}::test_with_a_job_on_each_place_the_newer_is_handed_out_and_the_other_drains"),
    ("the second place is used when nothing holds the first", CACHE,
     "        for place in places:\n            if self._needs_publish(place, master):\n",
     "        for place in places[::-1]:\n            if self._needs_publish(place, master):\n",
     f"{TEST}::test_a_key_nobody_overlaps_on_keeps_one_place"),
    ("the box writes in the second place without the key's lock", CACHE,
     "    return _key_lock(root.parent if root.name == _BESIDE_DIRNAME else root, served.name)\n",
     "    return _key_lock(root, served.name)\n",
     f"{TEST}::test_a_job_on_the_second_place_holds_it_and_takes_the_keys_lock"),
    ("a checkout at the second place belongs to no project", EXPLAIN,
     "        held = [*served_places(default_root(), project.name)]\n",
     "        held = [default_root() / project.name]\n",
     f"{TEST}::test_a_checkout_at_either_place_is_known_for_its_projects"),
]
