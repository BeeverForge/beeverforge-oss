"""Cut each claim of #1205 one at a time: a required check that declares where its findings live
is repaired from them, by the declared author's comment for the head, and asks a person, naming
the cause, when there are none.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1205_a_review_checks_findings_are_repaired.py
"""

TEST = "tests/test_a_required_review_check_is_repaired_from_its_findings.py"

_GH = "beeverforge/adapters/forge/github.py"
_CHECKS = "beeverforge/contracts/checks.py"
_MANIFEST = "beeverforge/contracts/manifest.py"
_MACHINE = "beeverforge/orchestrator/machine.py"
_ACTS = "beeverforge/runtime/temporal/activities.py"
_BOX = "beeverforge/runtime/boxed_job.py"
_REPAIRABLE = "beeverforge/runtime/repairable.py"
_FLOW = "beeverforge/testing/local_flow.py"

MUTATIONS = [
    # ── the manifest ──
    ("an unknown `findings` place is accepted",
     _MANIFEST,
     "        if v not in FINDINGS_PLACES:\n",
     "        if False:\n"),
    ("a comment declaration with no marker is accepted",
     _MANIFEST,
     "        if self.findings == \"comment\" and not self.marker.strip():\n",
     "        if False:\n"),
    ("a comment declaration with no author is accepted",
     _MANIFEST,
     "        if self.findings == \"comment\" and not self.author.strip():\n",
     "        if False:\n"),

    # ── the forge ──
    ("a declared status stays typed `unknown`",
     _GH,
     "                row[\"kind\"], row[\"declared\"] = \"code\", True\n",
     "                row[\"declared\"] = True\n"),
    ("a declared check's run is read for a log and re-run",
     _GH,
     "            if row.get(\"declared\"):\n"
     "                continue  # its findings are a comment, not this run's log\n",
     ""),
    ("any comment is taken for the findings, marker or not",
     _GH,
     "if isinstance(c, dict) and str(c.get(\"body\") or \"\").lstrip().startswith(marker)]",
     "if isinstance(c, dict)]"),
    ("a comment by anybody counts as the declared author's",
     _GH,
     "    return bool(got.strip()) and bare(got) == bare(declared)\n",
     "    return True\n"),
    ("`github-actions` and `github-actions[bot]` are two accounts",
     _GH,
     "        return login[:-len(\"[bot]\")] if login.endswith(\"[bot]\") else login\n",
     "        return login\n"),
    ("a comment naming any commit is taken for the head's",
     _GH,
     "            if head and any(head.lower().startswith(n) for n in named):\n",
     "            if head:\n"),
    ("the findings are handed over unredacted",
     _GH,
     "                return _redact(body.strip()), \"\"\n",
     "                return body.strip(), \"\"\n"),
    ("the oldest marked comment wins",
     _GH,
     "key=lambda c: str(c.get(\"createdAt\") or \"\"), reverse=True):",
     "key=lambda c: str(c.get(\"createdAt\") or \"\")):"),
    ("a comment naming no commit is said to name an older one",
     _GH,
     "        if not named_any:\n",
     "        if False:\n"),
    ("a failed read of the comments is said as no comment",
     _GH,
     "            raise RuntimeError(f\"GitHub did not list the comments on {pr}\"\n"
     "                               + (f\" ({why})\" if why else \"\"))\n",
     "            return \"\", f\"no comment on the pull request starts with '{marker}'\"\n"),

    # ── the table ──
    ("a failed findings read names no cause",
     _CHECKS,
     "        return \"\", f\"the forge could not be read for its findings ({str(exc)[:120]})\"\n",
     "        return \"\", \"\"\n"),
    ("the findings are handed over uncut",
     _CHECKS,
     "    text = bounded_evidence(str(text or \"\"), limit=MOST_FINDINGS_CHARS)\n",
     "    text = str(text or \"\")\n"),
    ("the findings are cut at a log's bound",
     _CHECKS,
     "    text = bounded_evidence(str(text or \"\"), limit=MOST_FINDINGS_CHARS)\n",
     "    text = bounded_evidence(str(text or \"\"))\n"),
    ("the findings are not headed as a review's",
     _CHECKS,
     "    return f\"{FINDINGS_HEADING} '{name}':\\n\\n{text}\", \"\"\n",
     "    return text, \"\"\n"),
    ("a declared check with no findings is asked about as one with no log",
     _CHECKS,
     "    explained = [c for c in blind if c.cause]\n",
     "    explained = []\n"),
    ("a declared check is handed the build logs too",
     _CHECKS,
     "    ordinary = [c for c in blind if c.name not in declared]\n",
     "    ordinary = blind\n"),
    ("findings behind a build log are not recognised",
     _CHECKS,
     "    return any(line.startswith(FINDINGS_HEADING) for line in evidence.splitlines())\n",
     "    return evidence.startswith(FINDINGS_HEADING)\n"),
    ("the forge is never told the declaration",
     _CHECKS,
     "    if declared:\n        forge.declared_checks = declared\n",
     "    if False:\n        forge.declared_checks = declared\n"),

    # ── the repair ──
    ("the findings are handed over under a build log's brief",
     _MACHINE,
     "            if carries_findings(ci_log) and not human:\n",
     "            if False:\n"),
    ("a review's findings are answered with a re-run of the failed jobs",
     _ACTS,
     "        if not carries_findings(evidence):\n",
     "        if True:\n"),
    ("the watch reads the checks with a forge told nothing",
     _ACTS,
     "    forge = await asyncio.to_thread(\n"
     "        lambda: _forge_reading_declared_checks(ProjectRegistry().get(inp.project), "
     "inp.pr_url))\n",
     "    forge = _forge_for(ProjectRegistry().get(inp.project))\n"),
    ("the repair gate reads the checks with a forge told nothing",
     _ACTS,
     "    return what_to_repair(lambda: _forge_reading_declared_checks(project, inp.pr_url),\n",
     "    return what_to_repair(lambda: _forge_for(project),\n"),
    ("the remote box reads the checks with a forge told nothing",
     _BOX,
     "            lambda: _told_the_declared_checks(build_forge(project, token=token), project),\n",
     "            lambda: build_forge(project, token=token),\n"),
    ("a box that cannot read its manifest says nothing",
     _BOX,
     "        print(f\"BEEVERFORGE_WARN: could not read the project's declared checks \"\n"
     "              f\"({str(exc)[:160]}) — reading its checks as before\", flush=True)\n",
     "        pass\n"),
    ("the repair hold does not say the evidence went away between the reads",
     _REPAIRABLE,
     "        if decision.why == NO_EVIDENCE:\n",
     "        if False:\n"),

    # ── the fake forge's contract ──
    ("the fake answers a field real gh does not know",
     _FLOW,
     "        if unknown:\n            done.returncode, done.stderr = 1, f'Unknown JSON field",
     "        if False:\n            done.returncode, done.stderr = 1, f'Unknown JSON field"),
    ("the fake answers every field, asked or not",
     _FLOW,
     "                done.stdout = json.dumps([{f: c[f] for f in fields} for c in rows])\n",
     "                done.stdout = json.dumps(rows)\n"),
    ("the forge's CI passes a head whatever its gate says",
     _FLOW,
     # re-pinned: the head's tree is extracted with `git archive`, not cloned
     "            passed = run_the_gate(Path(where), self.gate) == 0\n",
     "            passed = True\n"),
]
