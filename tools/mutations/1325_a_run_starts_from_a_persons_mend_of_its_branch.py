"""A run of a card whose branch a person mended starts from that mend — proven by breaking it.

THE CLAIMS:

  1. **A run starts from the commits a person left on the card's branch**, not from the base: the
     workspace is the branch, the baseline of the gates is no longer the base's, and the push
     carries the person's commits.
  2. **Only a run that is not a resume asks**, and a branch the factory made the tip of, a branch
     whose pull request merged or cannot be read, and a branch that is not there start as before.
  3. **The builder is told, as data**: names and subjects, one printable line each, bounded in
     length and number, never an address; and the words of a stranger can never close their fence.
"""

TEST = "tests/test_a_run_starts_from_a_persons_mend_of_its_branch.py"

MACHINE = "beeverforge/orchestrator/machine.py"
MEND = "beeverforge/orchestrator/a_persons_mend.py"
BASE = "beeverforge/adapters/agent/base.py"

MUTATIONS = [
    # ── 1. the run starts from the mend ────────────────────────────────────────────────────────
    ("a run never asks whether a person mended the branch", MACHINE,
     "mend = None if (resuming or old_landing) else self._a_persons_mend(ticket, branch, base)",
     "mend = None"),

    ("a run that found a mend still starts from the base", MACHINE,
     "from_the_branch = resuming or mend is not None or old_landing",
     "from_the_branch = resuming or old_landing"),

    ("a tree carrying a person's commits takes its baseline as if it were the base", MACHINE,
     "self._run_setup(ticket, ws, at_base=not from_the_branch)",
     "self._run_setup(ticket, ws, at_base=True)"),

    ("the builder's context never carries the mend", MACHINE,
     "ctx.a_mend = mend.lines() if mend is not None else []",
     "ctx.a_mend = []"),

    ("the builder's brief never names the commits", BASE,
     "    parts += a_mend_section(context.a_mend, nonce)\n",
     ""),

    # ── 2. when it is no mend ──────────────────────────────────────────────────────────────────
    ("a branch whose pull request merged is a mend", MACHINE,
     "                if self.forge.pr_merged(pr=pr):\n"
     "                    log.info(\"BEEVERFORGE_MEND_NOT_USED %s on %s: its pull request %s\", "
     "branch,\n",
     "                if False:\n"
     "                    log.info(\"BEEVERFORGE_MEND_NOT_USED %s on %s: its pull request %s\", "
     "branch,\n"),

    ("a pull request that cannot be read is taken for one that did not merge", MACHINE,
     "                if pr is None:\n"
     "                    log.info(\"BEEVERFORGE_MEND_UNREAD %s on %s: its pull request could not be \"\n",
     "                if False:\n"
     "                    log.info(\"BEEVERFORGE_MEND_UNREAD %s on %s: its pull request could not be \"\n"),

    ("the factory's own tip is a person's mend", MEND,
     "        if _is_the_bot(an, ae, bot) and _is_the_bot(cn, ce, bot):\n            break\n",
     ""),

    ("a branch with nothing past the factory's last commit is a mend of no commits", MEND,
     "    return Read(known=True, mend=Mend(tip=tip, commits=tuple(theirs)) if theirs else None)",
     "    return Read(known=True, mend=Mend(tip=tip, commits=tuple(theirs)))"),

    # ── 3. what the builder is told ────────────────────────────────────────────────────────────
    ("the commits' words may carry control characters and line breaks into the brief", MEND,
     "subject=_plain(subject)[:200]",
     "subject=subject[:200]"),

    ("a commit is named by its address, not its name", MEND,
     "by=_plain(an)[:80] or \"somebody\"",
     "by=_plain(ae)[:80] or \"somebody\""),

    ("the commits named are not bounded", MEND,
     "shown = self.commits[:NAMED]",
     "shown = self.commits"),

    ("the commits read are not bounded", MEND,
     "\"--first-parent\", f\"--max-count={READ}\",",
     "\"--first-parent\","),

    ("a stranger's commit words are not part of what the fence's marker is chosen against", BASE,
     "*context.waits_unread, *context.waits_can_mean, *context.a_mend]",
     "*context.waits_unread, *context.waits_can_mean]"),
]
