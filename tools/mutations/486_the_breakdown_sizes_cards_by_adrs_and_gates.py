"""#486: the breakdown sizes every card by the ADRs and declared gates of its source repositories,
proven by breaking each guard.

THE CLAIMS:
  1. the breakdown's prompt carries each source repository's ADRs (number, title, status, path)
     and the gates its `.beeverforge/project.yaml` declares, repo-wide then per component, and the
     module reads them from the mounted checkout and hands them over;
  2. the prompt states the four sizing rules, whatever was read;
  3. an unreadable ADR index or project.yaml is said as "could not be read", and neither it nor a
     reader that breaks stops the breakdown.

The guard is `tests/test_the_breakdown_sizes_cards_by_adrs_and_gates.py`; every row targets the
one test node that states its claim.
"""

TEST = "tests/test_the_breakdown_sizes_cards_by_adrs_and_gates.py"
PROMPT = f"{TEST}::test_the_prompt_carries_each_adr_and_each_declared_gate"
HANDED = f"{TEST}::test_the_breakdown_hands_the_role_the_adrs_and_gates_of_each_mounted_source"
COMPONENT = f"{TEST}::test_a_component_s_gates_are_listed_after_the_repository_s"
RULES = f"{TEST}::test_the_prompt_states_every_sizing_rule"
BAD_YAML = f"{TEST}::test_an_unreadable_project_yaml_is_said_and_the_breakdown_still_files"
BAD_ADRS = f"{TEST}::test_an_unreadable_adr_index_is_said_and_the_breakdown_still_files"
NOT_MOUNTED = f"{TEST}::test_a_source_not_checked_out_is_said_and_a_failing_reader_stops_nothing"

ROLE = "beeverforge/product/role.py"
MODULE = "beeverforge/product/module.py"
SIZING = "beeverforge/product/sizing.py"

MUTATIONS = [
    # ── 1. the ADRs and gates, read and in the prompt ──────────────────────────────────────────
    ("the read ADRs and gates are never appended to the prompt", ROLE,
     '            + "\\n\\n" + _sizing_section(rules),\n', "            ,\n", PROMPT),

    ("an ADR is listed without its title", SIZING,
     "{a.title or '(untitled)'}", "", PROMPT),

    ("an ADR is listed without its status", SIZING,
     "({a.status or 'no status'})", "", PROMPT),

    ("an ADR is listed without its path", SIZING,
     "({a.status or 'no status'}) - {a.path}", "({a.status or 'no status'})", PROMPT),

    ("the declared gates are never listed", SIZING,
     '            + f": {g.command}" for g in rules.gates]', '            for g in rules.gates]',
     PROMPT),

    ("a component's gates are never read", SIZING,
     "        gates.extend(_gate(n, v, component) for n, v in spec.validation.items())\n",
     "        pass\n", COMPONENT),

    ("the module never hands the role what it read", MODULE,
     '        out["rules"] = _sizing_rules(\n', '        out["rules"] = None and _sizing_rules(\n',
     HANDED),

    ("a mounted source is never found, so every source reads as not checked out", MODULE,
     "        return [sizing.read_rules(repo, _of(mounted, repo), _of(missing, repo) or \"\")",
     "        return [sizing.read_rules(repo, None, _of(missing, repo) or \"\")", HANDED),

    # ── 2. the sizing rules ────────────────────────────────────────────────────────────────────
    ("the sizing rules are not in the task", ROLE,
     '            + "\\n\\n" + BREAKDOWN_SIZING_RULES,\n', "            ,\n", RULES),

    ("the rule that a new cross-language dependency gets its own card is dropped", ROLE,
     '"whole. A new dependency that needs cross-language tests gets its own card. UI and backend "',
     '"whole. UI and backend "', RULES),

    ("a breakdown handed nothing implies it read the repositories", ROLE,
     "        return _SIZING_NOT_READ\n", '        return ""\n', RULES),

    # ── 3. unread is said, and stops nothing ───────────────────────────────────────────────────
    ("an unreadable project.yaml is not said", SIZING,
     'f"- the declared gates of {rules.repo} could not be read: {rules.gates_unread}; "',
     'f"- {rules.repo} gates: {rules.gates_unread}; "', BAD_YAML),

    ("an unreadable project.yaml stops the breakdown", SIZING,
     "    except Exception as exc:  # not YAML, refused, unreadable: one \"could not read\"\n",
     "    except OSError as exc:\n", BAD_YAML),

    ("unreadable ADRs are not said", SIZING,
     'f"- the ADRs of {rules.repo} could not be read: {rules.adrs_unread}; size "',
     'f"- {rules.repo} ADRs: {rules.adrs_unread}; size "', BAD_ADRS),

    ("a walk that fails stops the breakdown", SIZING,
     "    except Exception as exc:  # any failure of the walk is the same \"could not read\"\n",
     "    except KeyError as exc:\n", BAD_ADRS),

    ("a reader that breaks stops the breakdown", MODULE,
     "    except Exception:  # whatever broke, the breakdown sizes without it\n",
     "    except KeyError:\n", NOT_MOUNTED),

    ("why a source was not checked out is not carried", SIZING,
     'unread(repo, why_missing or "the source', 'unread(repo, "the source', NOT_MOUNTED),
]
