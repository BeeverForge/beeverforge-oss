"""A knowledge gate that cannot run holds an enforcing merge, and a knowledge build over the
ceiling refuses in one line (#457, #543), proven by breaking each claim.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/457_a_knowledge_gate_that_cannot_run_holds_an_enforcing_merge.py

Every new line that decides the behaviour is a row, and each row must be red.
"""

GATE_TEST = "tests/test_a_diff_git_refused_is_not_a_change_with_no_paths.py"
CLI_TEST = "tests/test_a_map_over_the_ceiling_is_not_published.py"
TEST = GATE_TEST

MACHINE = "beeverforge/orchestrator/machine.py"
POLICY = "beeverforge/orchestrator/merge_policy.py"
RUN = "beeverforge/contracts/run.py"
CLI = "beeverforge/cli.py"

MUTATIONS = [
    ("a diff git refused leaves an enforcing gate looking like a passing one", MACHINE,
     "            result.knowledge_note = f\"could not run — {exc}; nothing was judged\"\n"
     "            result.knowledge_unreadable = True\n",
     "            result.knowledge_note = f\"could not run — {exc}; nothing was judged\"\n",
     GATE_TEST),
    ("a gate that raised leaves an enforcing gate looking like a passing one", MACHINE,
     "            result.knowledge_note = f\"could not run ({str(exc)[:120]}) — nothing was "
     "judged\"\n            result.knowledge_unreadable = True\n",
     "            result.knowledge_note = f\"could not run ({str(exc)[:120]}) — nothing was "
     "judged\"\n",
     GATE_TEST),
    ("the merge policy ignores that the gate could not run", POLICY,
     "    if manifest.okf_gate == \"enforce\" and (\n"
     "            result.knowledge_stance in {\"amber\", \"dark\"} or "
     "result.knowledge_unreadable):\n",
     "    if manifest.okf_gate == \"enforce\" and (\n"
     "            result.knowledge_stance in {\"amber\", \"dark\"}):\n",
     GATE_TEST),
    ("the re-review decision loses that the gate could not run", RUN,
     "            \"test_census_after\": True, \"knowledge_stance\": True,\n"
     "            \"knowledge_unreadable\": True, \"preview_required\": True,\n",
     "            \"test_census_after\": True, \"knowledge_stance\": True,\n"
     "            \"preview_required\": True,\n",
     GATE_TEST),
    ("a knowledge build over the ceiling is left uncaught", CLI,
     "    except BundleOverCeiling as exc:\n",
     "    except LookupError as exc:\n",
     CLI_TEST),
    ("a knowledge build over the ceiling says nothing in its one line", CLI,
     "    except BundleOverCeiling as exc:\n"
     "        typer.echo(f\"✗ {exc}\")\n",
     "    except BundleOverCeiling as exc:\n"
     "        typer.echo(\"\")\n",
     CLI_TEST),
    ("a knowledge build over the ceiling succeeds anyway", CLI,
     "    except BundleOverCeiling as exc:\n"
     "        typer.echo(f\"✗ {exc}\")\n"
     "        raise typer.Exit(1) from None\n",
     "    except BundleOverCeiling as exc:\n"
     "        typer.echo(f\"✗ {exc}\")\n"
     "        raise typer.Exit(0) from None\n",
     CLI_TEST),
]
