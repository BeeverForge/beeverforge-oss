"""The pass that resolves a conflict has a role of its own and reads both sides (#1303) — proven by
breaking it.

THE CLAIMS. Every harness leads the pass with the role it is given, and only a conflict's is the
integrator's. It is handed the conflicts and what was merged to the base in those files, with the
card's objective where the card can be read.
"""

TEST = "tests/test_the_pass_on_a_conflict_is_an_integrators.py"

MACHINE = "beeverforge/orchestrator/machine.py"
SIDES = "beeverforge/orchestrator/integration.py"
ADAPTERS = "beeverforge/adapters/agent"

MUTATIONS = [
    ("the pass is sent in as the executor", MACHINE,
     "update={\"pass_role\": \"integrator\"}", "update={\"pass_role\": \"executor\"}"),

    ("the pass is not told what the other side is", MACHINE,
     "filter(None, (\"\\n\".join(f\"- {name}\" for name in files), other_side))",
     "filter(None, (\"\\n\".join(f\"- {name}\" for name in files), \"\"))"),

    ("the base's commits in the files are not named", SIDES,
     "    if rc == 0 and out.strip():\n        said.append(f\"What was merged",
     "    if False:\n        said.append(f\"What was merged"),

    ("the conflicts are not shown", SIDES,
     "    if rc == 0 and out.strip():\n        more =", "    if False:\n        more ="),

    ("a commit with no body breaks the reading", SIDES,
     "entry.strip(\"\\n\")", "entry.strip()"),

    ("a card named by its trailer is not found", SIDES,
     "_SUBJECT.search(subject) or _TRAILER.search(body)", "_SUBJECT.search(subject)"),

    ("a card that cannot be read fails the pass", SIDES,
     "    except Exception as exc:  # noqa: BLE001 — a card that cannot be read",
     "    except ZeroDivisionError as exc:  # noqa: BLE001 — a card that cannot be read"),

    *((f"{row} leads every repair with the executor's role", f"{ADAPTERS}/{row}.py",
       "role = role_prompt(context.pass_role)", "role = role_prompt(\"executor\")")
      for row in ("claude_code", "codex", "kimi", "opencode")),
]
