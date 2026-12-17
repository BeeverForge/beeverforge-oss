"""#486: the breakdown sizes every card by the ADRs and declared gates of its source repositories,
proven by breaking each guard.

THE CLAIMS:
  1. the breakdown's prompt carries each source repository's ADRs (number, title, status, path)
     and the gates its `.beeverforge/project.yaml` declares, repo-wide then per component, and the
     module reads them from the mounted checkout and hands them over;
  2. the prompt states the four sizing rules, whatever was read;
  3. an unreadable ADR index or project.yaml is said as "could not be read", and neither it nor a
     reader that breaks stops the breakdown.

And, from the review of PR #836: the ADRs are read from what `docs.constraints` declares (inside
the checkout), the heuristic only when nothing is declared, and a declared path that finds nothing
is "could not be shown"; the conventions (`docs.guidelines`, components' `guidelines`) reach the
prompt, bounded and naming what is left out; the own source's gates are read by the loader at the
project's `manifest_path`; one failing source leaves the others read; the sources are read once.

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
CONSTRAINTS = f"{TEST}::test_the_adrs_are_read_from_what_docs_constraints_declares"
NOT_SHOWN = f"{TEST}::test_a_declared_constraints_path_that_finds_nothing_is_never_said_as_no_adrs"
CONTAINED = f"{TEST}::test_a_declared_constraints_path_never_reads_outside_the_checkout"
GUIDELINE = f"{TEST}::test_a_declared_guideline_reaches_the_prompt_beside_the_adrs"
BOUNDED = f"{TEST}::test_the_conventions_are_bounded_and_name_what_they_leave_out"
MANIFEST_PATH = f"{TEST}::test_the_gates_are_read_from_the_projects_declared_manifest_path"
LOADER = f"{TEST}::test_the_projects_own_source_is_read_by_the_loader_with_its_context"
ONE_FAILS = f"{TEST}::test_one_failing_source_leaves_every_other_source_read"
ONCE = f"{TEST}::test_the_sources_are_read_once_per_breakdown"
SOME_UNREAD = f"{TEST}::test_some_adrs_unread_is_said_apart_from_all_of_them_unread"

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
     "sizing.read_rules(repo, _of(mounted, repo), _of(missing, repo)",
     "sizing.read_rules(repo, None, _of(missing, repo)", HANDED),

    # ── 2. the sizing rules ────────────────────────────────────────────────────────────────────
    ("the sizing rules are not in the task", ROLE,
     '            + "\\n\\n" + BREAKDOWN_SIZING_RULES\n', "", RULES),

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
     "    except Exception:  # whatever broke, the breakdown sizes without this source\n",
     "    except KeyError:\n", NOT_MOUNTED),

    # ── the review of PR #836 ──────────────────────────────────────────────────────────────────
    ("the ADRs are found only by the heuristic, never by docs.constraints", SIZING,
     "paths = _declared_adr_files(checkout, declared) if declared else _adr_files(checkout)",
     "paths = _adr_files(checkout)", CONSTRAINTS),

    ("the prompt does not say where the ADRs were read from", SIZING,
     'return f"ADRs ({rules.adrs_from}):" if rules.adrs_from else "ADRs:"',
     'return "ADRs:"', CONSTRAINTS),

    ("a declared path that finds nothing reads as no ADRs", SIZING,
     "    if declared:\n        return [], (f\"`docs.constraints` names",
     "    if False:\n        return [], (f\"`docs.constraints` names", NOT_SHOWN),

    ("a declared glob that climbs out of the checkout is read", SIZING,
     "            if p.resolve().is_relative_to(root)]", "            ]", CONTAINED),

    ("the conventions are never put in the prompt", SIZING,
     '"Conventions:",\n                *_convention_lines(one),', '"Conventions:",', GUIDELINE),

    ("every declared convention is put in, past the bound", SIZING,
     "    kept = named[:CONVENTIONS_PER_REPOSITORY]\n", "    kept = named\n", BOUNDED),

    ("a convention is put in whole, past its character bound", SIZING,
     "text=text[:CONVENTION_CHARS].rstrip()", "text=text.rstrip()", BOUNDED),

    ("the conventions past the bound are not named", SIZING,
     "[rel for _, rel in named[CONVENTIONS_PER_REPOSITORY:]]", "[]", BOUNDED),

    ("the manifest is always read at the default path", SIZING,
     'rel = str(getattr(project, "manifest_path", "") or namespace.MANIFEST)',
     "rel = namespace.MANIFEST", MANIFEST_PATH),

    ("the own source is not read with the registry's row", MODULE,
     "row = project if own and repo_match(repo, own) else None", "row = None", MANIFEST_PATH),

    ("the own source is not read by the loader", SIZING,
     "        if project is not None:\n            from beeverforge import loader",
     "        if False:\n            from beeverforge import loader", LOADER),

    ("one failing source stops the breakdown", MODULE,
     "        return sizing.unread(repo, _SIZING_READER_BROKE)\n", "        raise\n", ONE_FAILS),

    # re-pinned 2026-12-14: the parts with no card go with them
    ("the sources are read a second time for the sizing", MODULE,
     'inputs = _breakdown_inputs(self, issues_for, carrying_work, sources, missing,',
     'inputs = _breakdown_inputs(self, issues_for, carrying_work, self._sources(), missing,', ONCE),

    ("some ADRs unread is said as all of them unread", SIZING,
     "    if rules.adrs_unread and rules.adrs:", "    if False:", SOME_UNREAD),

    ("why a source was not checked out is not carried", SIZING,
     'unread(repo, why_missing or "the source', 'unread(repo, "the source', NOT_MOUNTED),
]
