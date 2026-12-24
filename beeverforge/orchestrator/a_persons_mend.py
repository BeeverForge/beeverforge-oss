"""A person's mend of a card's branch: the commits on it that the factory did not make (#1325).

WHAT WAS SEEN (a trial deployment). A card's run ended without delivering and its branch
stayed on the forge. A person pushed a real commit to it and asked for the card again. The new run
started from the base, built the card a second time, and at its push put the person's commit aside
on `<branch>-kept-<sha>` (`Workspace.lease`, by design: a tip a run never saw is kept, not lost).
Nothing was lost, and the person's work was not used either: a card mended by a person was done
again by the builder.

THE RULE. When the branch on the forge ends in commits the factory did not make, the run starts
FROM THAT TIP (`checkout_existing`, the box's way to start from a pushed branch, as a resume and a
repair do), and the builder's brief says which commits they are and by whom, so it completes them
against the criteria instead of redoing them.

WHAT THE CODE CAN REALLY KNOW is what git records. A commit is the factory's when its author AND its
committer are the job's bot (`_commit` writes both). The mend is the run of newest
commits, walking back from the tip, that are not: it stops at the first commit the bot made. So a
tip the bot made (an earlier run's own work), a branch with nothing past the base and a branch that
does not exist are no mend, and the run starts as it always did. A branch that cannot be read is
no mend either, said in the log: an ordinary run starts as it always did. The one run that builds
under an open pull request (#1303) asks this of a branch it would replace: there an unread branch
is not known to be nobody's commit, so it is taken as a person's and holds for a person. The run
history is not
read: whether the person's commit is newer than the card's last ending adds nothing a bot-made tip
does not already say, because a run that ended wrote its own tip and a person's commit comes after
it.
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
from dataclasses import dataclass

log = logging.getLogger(__name__)

#: How many commits the brief names, newest first; the rest are counted. A mend is a few commits.
NAMED = 20
#: How many commits are read from the branch at most, newest first: a branch that diverged long ago
#: must not turn the question into a listing of its whole history. Hit, the mend is the newest
#: commits read and the count says "at least".
READ = 500
_SEP = "\x1f"


@dataclass(frozen=True)
class Commit:
    sha: str       # twelve hex
    by: str        # the author's NAME, never an address
    subject: str


@dataclass(frozen=True)
class Read:
    """What asking `branch` came to: `known` is False when the branch or its commits could not be
    asked for or read, which is a different fact from `mend is None` (nobody committed)."""
    known: bool
    mend: Mend | None


@dataclass(frozen=True)
class Mend:
    tip: str
    commits: tuple[Commit, ...]    # newest first

    def lines(self) -> list[str]:
        """One line a commit for the brief, the oldest first as they were made, and how many more
        there are than are named."""
        shown = self.commits[:NAMED]
        out = [f"{c.sha} {c.by}: {c.subject}" for c in reversed(shown)]
        if len(self.commits) > len(shown):
            more = len(self.commits) - len(shown)
            out.append(f"[{more}{'+' if len(self.commits) >= READ else ''} older commit(s) not "
                       f"listed]")
        return out


def _plain(text: str) -> str:
    """One line of printable words: a stranger's text keeps no control character, no line break."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _is_the_bot(name: str, email: str, bot) -> bool:
    return bool((email and email.lower() == str(bot.email).lower())
                or (name and name == bot.name and not email))


def find(url: str | None, branch: str, base: str, bot) -> Mend | None:
    """The person's mend on `branch` at `url`, or None. One `ls-remote`, and a fetch into a
    throwaway bare repository only when the branch exists; nothing of the run's tree is touched."""
    return probe(url, branch, base, bot).mend


def probe(url: str | None, branch: str, base: str, bot) -> Read:
    """The person's mend on `branch` at `url`, and whether the branch could be read at all: a
    branch that could not be asked for or read is `known=False`, not the same fact as no
    person's commit."""
    from beeverforge import gitcredential, gitowner, gitpin
    from beeverforge.preview.demand import ls_remote, redact

    if not url or not branch or not base:
        return Read(known=False, mend=None)
    tip = ls_remote(url, branch)
    if not tip:
        if tip is None:
            log.info("BEEVERFORGE_MEND_UNREAD the branch %s could not be asked for, so whether a "
                     "person committed to it is not known", branch)
        return Read(known=tip is not None, mend=None)
    import os

    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    try:
        with tempfile.TemporaryDirectory(prefix="bf-a-mend-") as tmp, \
                gitowner.upload_pack(url) as served:
            for command in (
                    gitpin.argv(["init", "-q", "--bare", tmp]),
                    # no blobs: the commits' authors are all this reads
                    gitpin.argv(["-C", tmp, "fetch", "-q", "--no-tags", "--filter=blob:none",
                                 *served, "--", url, f"+refs/heads/{branch}:refs/heads/tip",
                                 f"+refs/heads/{base}:refs/heads/base"]),
                    ):
                command, signed = gitcredential.signed(command, env)
                done = subprocess.run(command, capture_output=True, text=True, timeout=120,
                                      check=False, env=signed)
                if done.returncode:
                    log.info("BEEVERFORGE_MEND_UNREAD %s could not be read against %s (%s), so "
                             "whether a person committed to it is not known", branch, base,
                             redact(done.stderr.strip()[:160]))
                    return Read(known=False, mend=None)
            done = subprocess.run(
                gitpin.argv(["-C", tmp, "log", "--first-parent", f"--max-count={READ}",
                             f"--format=%H{_SEP}%an{_SEP}%ae{_SEP}%cn{_SEP}%ce{_SEP}%s",
                             "refs/heads/base..refs/heads/tip"]),
                capture_output=True, text=True, timeout=60, check=False)
            if done.returncode:
                log.info("BEEVERFORGE_MEND_UNREAD the commits of %s could not be listed (%s)",
                         branch, redact(done.stderr.strip()[:160]))
                return Read(known=False, mend=None)
    except (OSError, subprocess.SubprocessError, gitowner.Refused) as exc:
        log.info("BEEVERFORGE_MEND_UNREAD %s could not be read (%s), so whether a person "
                 "committed to it is not known", branch, redact(str(exc)[:160]))
        return Read(known=False, mend=None)
    theirs: list[Commit] = []
    for line in done.stdout.splitlines():
        sha, an, ae, cn, ce, subject = (line.split(_SEP, 5) + [""] * 6)[:6]
        if _is_the_bot(an, ae, bot) and _is_the_bot(cn, ce, bot):
            break
        theirs.append(Commit(sha=sha[:12], by=_plain(an)[:80] or "somebody",
                             subject=_plain(subject)[:200]))
    return Read(known=True, mend=Mend(tip=tip, commits=tuple(theirs)) if theirs else None)


def already_kept_aside(url: str | None, branch: str, tip: str) -> bool:
    """Whether `tip` is already copied aside on `<branch>-kept-<its first 12 hex>` (#11,
    `adapters.sandbox.host_push.keep_the_remote_tip`): a push of THIS CARD'S OWN run already tried,
    and was refused, to replace it — so it is not a person's mend to build on, whoever's name git
    carries on it (a rehearsal that plants a foreign-looking commit with the factory's own
    credential is still this card's own failed replacement, not a person's).

    Never True on a remote that cannot be read: unknown never changes how a run starts, the same
    rule `find` keeps."""
    from beeverforge.preview.demand import ls_remote

    return bool(ls_remote(url, f"{branch}-kept-{tip[:12]}"))
