"""#681, proven by breaking it — a refresh does not publish a map over the read ceiling.

THE CLAIMS:

  1. A document over `yaml_io.MAX_BYTES` is refused, and the refresh treats the map as unchanged.
  2. The concept renewal still runs when the map is refused.
  3. The refusal is logged once, naming the document, its size, the ceiling and the largest module.
"""

TEST = "tests/test_a_map_over_the_ceiling_is_not_published.py"

BUNDLE = "beeverforge/knowledge/bundle.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("the writer does not refuse an over-ceiling document",
     BUNDLE, "    if size > yaml_io.MAX_BYTES:\n        raise BundleOverCeiling(",
     "    if False:\n        raise BundleOverCeiling("),

    ("the refresh lets the refusal escape as a failed round",
     ACTIVITIES, "        except BundleOverCeiling as exc:",
     "        except KeyboardInterrupt as exc:"),

    # re-pinned 2026-12-14: the refusal is kept, for the judgement to say by how much (#1460)
    ("the refusal returns from the refresh and the concept renewal never runs",
     ACTIVITIES, "            map_changed, over = False, exc\n",
     '            return "unchanged"\n'),

    ("the refresh counts the refused map as changed",
     ACTIVITIES, "            map_changed, over = False, exc\n",
     "            map_changed, over = True, exc\n"),

    ("the refusal does not name the largest module",
     BUNDLE,
     # re-pinned 2026-12-14: the refusal carries by how much (#1460)
     'f"read back, it would be refused and the map ignored; largest module: "\n'
     '            f"{_largest_module(bundle)}", over=',
     '"read back, it would be refused and the map ignored", over='),

    ("the refusal is not logged",
     ACTIVITIES,
     '            activity.logger.warning("knowledge refresh for %s: %s", inp.project, exc)\n',
     ""),
]
