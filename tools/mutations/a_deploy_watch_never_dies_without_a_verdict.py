# ruff: noqa: E501 — anchors are exact lines of the code they cut
"""A deploy watch that cannot finish never leaves its card in nobody's sight, proven by breaking it.

THE CLAIMS, each held by `tests/test_a_deploy_watch_never_dies_without_a_verdict.py`:

  1. **A read that the network cut is asked again** (`adapters/azure_devops.py`): a reset, a
     timeout, a 429 or a 5xx on a GET; never a refusal, never a write.
  2. **A watch whose read fails goes on** (`DeployWatchWorkflow`), and one that never got an answer
     says why on the card's row.
  3. **A merged card no watch parked is read by the round** (`reading.merged_unconfirmed`), and
     delivered when a green run contains its merge — never on a red or unplaced one.
  4. **It is in the blockers list** once no watch can still be on it.
"""

TEST = "tests/test_a_deploy_watch_never_dies_without_a_verdict.py"

ADO = "beeverforge/adapters/azure_devops.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
CATALOG = "beeverforge/actions/catalog.py"
READING = "beeverforge/lifecycle/reading.py"
LOOK = "beeverforge/runtime/later_deploy.py"
BLOCKERS = "beeverforge/product/blockers.py"

MUTATIONS = [
    ("a read that was reset is not asked again", ADO,
     "    return exc.unreached or (status is not None and (status == 429 or 500 <= status < 600))\n",
     "    return False\n"),

    ("a refusal is asked again", ADO,
     "(status == 429 or 500 <= status < 600))\n",
     "(status == 429 or 400 <= status < 600))\n"),

    ("a write is sent again", ADO,
     "        tries = _READ_TRIES if method.upper() == \"GET\" else 1\n",
     "        tries = _READ_TRIES\n"),

    ("a body cut by a reset is not a failure to be reached", ADO,
     "        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:\n",
     "        except urllib.error.URLError as exc:\n"),

    ("a failed read ends the watch", WORKFLOW,
     "                if not workflow.patched(_SURVIVES_A_FAILED_READ):\n                    raise\n",
     "                raise\n"),

    ("a watch that never got an answer does not say why", WORKFLOW,
     "why=unread if workflow.patched(_LEAVES_ITS_ROW) else \"\")",
     "why=\"\")"),

    ("a read that answered later is still said to have failed", WORKFLOW,
     "            unread = \"\"\n            status = probe.get(\"status\")\n",
     "            status = probe.get(\"status\")\n"),

    ("the round reads only the cards a watch parked", CATALOG,
     "            if reading.held_by_its_deploy(history) or reading.merged_unconfirmed(history)]\n",
     "            if reading.held_by_its_deploy(history)]\n"),

    ("a merged card no watch parked is refused as not held by its deploy", CATALOG,
     "            and not reading.merged_unconfirmed(history)):\n        return {**out, \"why\": \"its deploy does not hold it\"}",
     "            ):\n        return {**out, \"why\": \"its deploy does not hold it\"}"),

    ("a card whose record holds a later move is read as merged and unconfirmed", READING,
     "    return bool(stands) and _settled(stands[-1], \"merged\", \"merged\")\n",
     "    return any(_settled(m, \"merged\", \"merged\") for m in stands)\n"),

    ("a failed run delivers the card", LOOK,
     "        if status != \"success\" or not sha:\n",
     "        if not sha:\n"),

    ("a run the forge could not place delivers the card", LOOK,
     "        if said is True:\n",
     "        if said is not False:\n"),

    ("a merged card nobody is checking is not in the list", BLOCKERS,
     "        if reading.merged_unconfirmed(history) and _unwatched_by_now(history):\n",
     "        if False:\n"),

    ("a merge only just made is listed as nobody's", BLOCKERS,
     "    return (datetime.now(UTC) - at).total_seconds() > _WATCH_ENDS_BY\n",
     "    return True\n"),
]
