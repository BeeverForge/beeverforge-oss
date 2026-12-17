"""A refresh is judged by the map it leaves and the descriptions it leaves behind — proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1460_the_refresh_judges_what_it_left.py
"""

TEST = "tests/test_the_refresh_judges_what_it_left.py"
JUDGED = "beeverforge/knowledge/judged.py"
BEHIND = "beeverforge/knowledge/behind.py"
RENEW = "beeverforge/onboarding/renew.py"
ACTS = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    # ── the generator ─────────────────────────────────────────────────────────────────────────
    ("a link to nothing is a source of the map, which is untrusted the moment it is made",
     "beeverforge/knowledge/generator.py",
     "            if not (repo / rel).is_file():\n                continue\n", ""),
    # ── the map its readers will be given ─────────────────────────────────────────────────────
    ("a map behind the code is judged served", JUDGED,
     "    if is_trustworthy(bundle, checkout):\n        return \"\"\n",
     "    if True:\n        return \"\"\n"),
    ("a map over the ceiling does not say by how much", JUDGED,
     "    if over is not None:\n", "    if False:\n"),
    ("a round that published a map no reader is given says published", ACTS,
     "        why = _what_is_live_is_not_served(context_url, subpath, Path(repo_path), over)\n",
     "        why = \"\"\n"),
    ("a round that left the old map live over the ceiling says unchanged", ACTS,
     "            why = why_not_served(published, Path(repo_path), over=over)\n",
     "            why = \"\"\n"),
    # ── what is left behind ───────────────────────────────────────────────────────────────────
    ("a backlog that shrinks is said", BEHIND,
     "    shrank = memory is not None and len(now) < len(before)\n",
     "    shrank = False\n"),
    ("an episode is said every round once it is stuck", BEHIND,
     "    tell = streak >= STUCK_ROUNDS and not told\n",
     "    tell = streak >= STUCK_ROUNDS\n"),
    ("a round with nothing behind keeps the memory", BEHIND,
     "    if not now:\n        return None, False\n",
     "    if not now:\n        return memory, False\n"),
    ("the memory is not written into the manifest", RENEW,
     "                             stale_gaps=stale_gaps, behind=memory)\n",
     "                             stale_gaps=stale_gaps, behind=None)\n"),
    ("an answer that cannot be read is said as a refusal", RENEW,
     "    if detail.startswith(UNREADABLE_ANSWER):\n        return remembered.UNREADABLE\n",
     "    if detail.startswith(UNREADABLE_ANSWER):\n        return remembered.REFUSED\n"),
    ("a round with nothing behind does not publish the clearing", RENEW,
     "        cleared = previous is not None and previous.behind is not None\n",
     "        cleared = False\n"),
    ("the operators are never told", ACTS,
     "        _tell_what_is_behind(project, repo, renewal)\n", ""),
    ("the notice does not say why each area is behind", "beeverforge/runtime/ready.py",
     "        parts.append(f\"{words.get(f'behind_{why}', why)}: {shown}{more}\")\n",
     "        parts.append(shown)\n"),
]
