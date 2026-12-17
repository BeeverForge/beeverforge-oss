"""A card a project's deploy left undelivered is read again on every tick for every project whose
rounds are on, whatever its pickup says."""

TEST = "tests/test_a_held_card_is_delivered_on_the_tick_whatever_the_pickup_says.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
LATER = "beeverforge/runtime/later_deploy.py"

MUTATIONS = [
    ("the tick never looks at the held cards", ACTIVITIES,
     "    await _deliver_what_a_green_run_holds(held)\n",
     "    pass\n"),
    ("only a project whose pickup is on is looked at", ACTIVITIES,
     "    held = [p for p in ProjectRegistry().list() if getattr(p, \"rounds\", \"on\") != \"off\"]\n",
     "    held = [p for p in ProjectRegistry().list() if p.enabled]\n"),
    ("a project whose rounds are off is looked at too", ACTIVITIES,
     "    held = [p for p in ProjectRegistry().list() if getattr(p, \"rounds\", \"on\") != \"off\"]\n",
     "    held = list(ProjectRegistry().list())\n"),
    ("a pickup-off project is polled for new cards", ACTIVITIES,
     "        if not p.enabled:\n            continue\n        if before_its_code(p):",
     "        if before_its_code(p):"),
    ("the tick keeps the hourly throttle", ACTIVITIES,
     "await asyncio.to_thread(later_deploy.read_again, p, HELD_LOOK_EVERY)",
     "await asyncio.to_thread(later_deploy.read_again, p)"),
    ("a failed look stops the tick", ACTIVITIES,
     "        except Exception as exc:  # noqa: BLE001 — the tick goes on; the hourly round looks too\n",
     "        except KeyError as exc:  # noqa: BLE001 — the tick goes on; the hourly round looks too\n"),
]
