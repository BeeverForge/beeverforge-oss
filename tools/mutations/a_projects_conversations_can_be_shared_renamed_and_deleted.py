"""A project's conversations can be shared, renamed and deleted (#1029, #1023), proven by
breaking each guard.

CLAIMS, each cut here and each required to go red:

  1. **A shared conversation is one the product registered.** The socket and every row refuse a
     `room:<id>` nobody opened, and the registry is the product's own: another product is told
     "not found" for an id of this one's.
  2. **Who manages a shared conversation**: the person who opened it and the product's admins;
     nobody else; and the room is nobody's to rename or delete.
  3. **Deleting a shared conversation takes it out of the registry and lists what stays.**
  4. **Sharing a private conversation moves it**: lines, files; the private lines are erased; it
     says who shared it and when; a proposal still waiting stops it.
  5. **Who can read a conversation is said before anybody writes.**

The guard under test: `tests/test_a_projects_conversations_can_be_shared_renamed_and_deleted.py`.
"""

TEST = "tests/test_a_projects_conversations_can_be_shared_renamed_and_deleted.py"

CATALOG = "beeverforge/actions/catalog.py"
CHAT = "beeverforge/api/product_chat.py"
SHARED = "beeverforge/product/shared.py"
SESSIONS = "beeverforge/product/sessions.py"
ROLLBACK_TEST = "tests/test_sharing_a_private_conversation_rolls_back_whole.py"
TRANSCRIPT = "beeverforge/memory/transcript.py"

MUTATIONS = [
    # ── 1. a shared conversation is one the product registered ────────────────────────────────────
    ("a room name nobody opened is accepted by the rows", CATALOG,
     "    if proj is not None and key.startswith(shared.PREFIX):",
     "    if False:"),

    ("a room name nobody opened is accepted by the socket", CHAT,
     "    if key.startswith(shared.PREFIX):",
     "    if False:"),

    ("the registry is shared by every product", SHARED,
     "    return product_state_dir(product) / \"shared_conversations.json\"",
     "    return product_state_dir(\"every-product\") / \"shared_conversations.json\""),

    # ── 2. who manages a shared conversation ──────────────────────────────────────────────────────
    ("anybody may rename or delete a shared conversation", CATALOG,
     "    return bool(by.id) and (item.created_by == by.id\n"
     "                            or may_act(proj, by.id, via=getattr(by, \"via\", \"\") or \"api\"))",
     "    return True"),

    ("a product admin may not manage a shared conversation", CATALOG,
     "    return bool(by.id) and (item.created_by == by.id\n"
     "                            or may_act(proj, by.id, via=getattr(by, \"via\", \"\") or \"api\"))",
     "    return bool(by.id) and item.created_by == by.id"),

    ("the room may be renamed and deleted like a shared conversation", CATALOG,
     "    if str(thread or \"\").strip() == proj.name:\n"
     "        return None, refused(DENIED,",
     "    if False:\n"
     "        return None, refused(DENIED,"),

    ("the list says everybody may manage", CATALOG,
     "        one[\"can_manage\"] = bool(by.id) and (one[\"created_by\"] == by.id or admin)",
     "        one[\"can_manage\"] = True"),

    # ── 3. deleting ───────────────────────────────────────────────────────────────────────────────
    ("a deleted shared conversation stays in the registry", SESSIONS,
     "        shared.forget(key, conversation)\n    log.warning(\"BEEVERFORGE_PRODUCT_CONVERSATION_DELETED",
     "        pass\n    log.warning(\"BEEVERFORGE_PRODUCT_CONVERSATION_DELETED"),

    ("deleting does not say what stays", SESSIONS,
     "    stays: tuple[str, ...] = STAYS",
     "    stays: tuple[str, ...] = ()"),

    # ── 4. sharing ────────────────────────────────────────────────────────────────────────────────
    ("sharing leaves the private lines where they were", SESSIONS,
     "        transcript.erase(project, thread=conversation)\n"
     "        from beeverforge.memory import people\n",
     "        from beeverforge.memory import people\n"),

    ("sharing leaves the private conversation's rolling summary", SESSIONS,
     "        thread.forget(project, conversation)\n        forget_remembered(",
     "        forget_remembered("),

    ("sharing leaves the files behind", SESSIONS,
     "        files = attachments.move_conversation(key, conversation, item.key)",
     "        files = 0"),

    ("sharing copies the lines to the same conversation", TRANSCRIPT,
     "            project=str(row.get(\"project\") or row.get(\"pk\") or where.key), ticket=target,",
     "            project=str(row.get(\"project\") or row.get(\"pk\") or where.key), ticket=source,"),

    ("a shared conversation does not say who shared it", SHARED,
     "        return self.created_by if self.shared_from_private else \"\"",
     "        return \"\""),

    ("a proposal waiting does not stop the sharing", CATALOG,
     "    if staging.waiting_in(proj, conversation, by.id) is not None:",
     "    if False:"),

    # ── 5. who can read it, said up front ─────────────────────────────────────────────────────────
    ("a private conversation is said to be the project's", SHARED,
     "    if is_private(key):\n        return {\"audience\": \"owner\"",
     "    if False:\n        return {\"audience\": \"owner\""),

    ("an unreadable registry blocks `project forget`", SHARED,
     "    except Exception:  # noqa: BLE001 — the file is unlinked all the same, and the log says so\n",
     "    except ZeroDivisionError:\n"),

    # ── 4b. a share that fails is taken back whole (review of the flow-v2 PR) ─────────────────────
    ("the rollback does not take the plan back", SESSIONS,
     "                (\"plan\", lambda: plans.move_conversation(project, item.key, conversation)),\n",
     "", ROLLBACK_TEST),

    ("a rollback step that fails hides the steps after it", SESSIONS,
     "            except Exception:  # noqa: BLE001 — said, and the rest of the rollback goes on",
     "            except ZeroDivisionError:", ROLLBACK_TEST),

    ("a rollback step that fails is not said", SESSIONS,
     "                log.warning(\"BEEVERFORGE_PRODUCT_SHARE_NOT_ROLLED_BACK product=%s step=%s \"\n"
     "                            \"shared=%s\", key, step, item.key, exc_info=True)",
     "                pass", ROLLBACK_TEST),
]
