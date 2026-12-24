"""A dated archive of what a deployment cannot rebuild - the other half of keeping conversations
for good (lot 6, section 4.6 (6)).

WHY IT EXISTS. Conversations no longer expire, so a lost disk is a lost memory of every person who
ever talked to the role. Two sets of files matter and they are not the same:

  · THE SOURCE OF TRUTH is the metrics store (the conversation rows, the audit trail, the people)
    and the product state that nothing derives: the shared-conversations registry, the names
    people gave their conversations, attachments, documents, imports, the plans the role laid out;
  · THE DERIVED files are the product index, the search record and the recall index. They are
    rebuilt from the first set in minutes and are NOT in the archive: a backup holding them would
    hold a second copy of every conversation's words that a deletion has to reach.

THE STORE IS COPIED BY ITS OWN BACKUP (`SqliteMetricsSink.backup`, WAL-safe, `0600`), never by
copying the file; a deployment whose store has none of its own (a table with point-in-time
recovery) is said in the report rather than skipped in silence.

HOW LONG IT IS KEPT IS THE DELETION'S PROMISE. An archive older than `BEEVERFORGE_BACKUP_KEEP_DAYS`
(30 by default) is deleted by the next run, so a conversation a person deleted can still exist in an
archive for that long and no longer (the archives of the last N days are kept, today's included):
say that number to whoever asks. A restore is the reverse of
this file and is written in `docs/rotation-and-retention.md`.

NEVER SILENT. A run that could not write the archive raises; the scheduled activity fails and the
next day's run is the retry. Nothing is pruned unless the new archive is in place.
"""

from __future__ import annotations

import logging
import os
import re
import tarfile
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

log = logging.getLogger("beeverforge.backup")

BACKUP_DIR_ENV = "BEEVERFORGE_BACKUP_DIR"
KEEP_DAYS_ENV = "BEEVERFORGE_BACKUP_KEEP_DAYS"
DEFAULT_KEEP_DAYS = 30

PREFIX = "beeverforge-backup-"
SUFFIX = ".tar.gz"
_NAME = re.compile(rf"^{re.escape(PREFIX)}(\d{{4}}-\d{{2}}-\d{{2}}){re.escape(SUFFIX)}$")

#: What is derived, and so never archived: the product index, the search record, the recall index
#: and the publications the schedules rebuild. By name, in whatever directory they are met.
#: The tech lead's bench and the changes it filed are copies of the code, rebuilt from the forge;
#: the harness's own folder in a role's home (`.claude`) holds a second copy of the conversation's
#: words, which a deletion has to reach and the platform's own record makes good;
#: a conversation's ground is a view of the checkouts and sits beside them, not under a state
#: directory, so no archive reaches it.
DERIVED = frozenset({"index", "searches.jsonl", "recall-index.json", "board.json",
                     "work-history.json", "delivery", "bench", "techlead-changes", ".claude"})


class NotConfigured(RuntimeError):
    """`BEEVERFORGE_BACKUP_DIR` is not set: there is nowhere to write, and nothing is written."""


@dataclass
class Report:
    """What a run wrote, and what it removed."""

    path: Path
    size: int
    keep_days: int
    members: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    pruned: list[str] = field(default_factory=list)

    def said(self) -> str:
        parts = [f"wrote {self.path} ({self.size} bytes, {len(self.members)} files)",
                 f"kept for {self.keep_days} days"]
        if self.pruned:
            parts.append(f"removed {len(self.pruned)} older archive(s): {', '.join(self.pruned)}")
        if self.skipped:
            parts.append("not included: " + "; ".join(self.skipped))
        return " - ".join(parts)


def backup_dir() -> Path | None:
    """The directory the archives go to, or None when the operator set none."""
    raw = (os.environ.get(BACKUP_DIR_ENV) or "").strip()
    return Path(raw).expanduser() if raw else None


def keep_days() -> int:
    """How many days an archive is kept: a positive whole number, else 30 and said in the log."""
    raw = (os.environ.get(KEEP_DAYS_ENV) or "").strip()
    if not raw:
        return DEFAULT_KEEP_DAYS
    try:
        days = int(raw)
    except ValueError:
        days = 0
    if days < 1:
        log.warning("%s=%r is not a positive whole number of days - archives are kept %d days",
                    KEEP_DAYS_ENV, raw, DEFAULT_KEEP_DAYS)
        return DEFAULT_KEEP_DAYS
    return days


def run(*, now: datetime | None = None, projects=None) -> Report:
    """Write today's archive and prune the old ones. RAISES `NotConfigured` with no directory, and
    whatever the stores raise: a backup that did not happen is never reported as one."""
    target = backup_dir()
    if target is None:
        raise NotConfigured(f"{BACKUP_DIR_ENV} is not set - there is nowhere to write a backup")
    moment = now or datetime.now(UTC)
    days = keep_days()
    if projects is None:
        from beeverforge.registry import ProjectRegistry

        # one this version refuses for a word keeps its state all the same: it is copied too
        projects = ProjectRegistry().all_registered()
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    final = target / f"{PREFIX}{moment.date().isoformat()}{SUFFIX}"
    report = Report(path=final, size=0, keep_days=days)
    with tempfile.TemporaryDirectory(dir=target, prefix=".writing-") as work:
        staged = Path(work)
        _metrics(staged, report)
        archive = staged / "archive.tar.gz"
        fd = os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle, tarfile.open(fileobj=handle, mode="w:gz") as tar:
            if (staged / "metrics.sqlite").is_file():
                tar.add(staged / "metrics.sqlite", arcname="metrics.sqlite")
            _product_state(tar, projects, report)
        os.replace(archive, final)
    _say_the_keys(report)
    report.size = final.stat().st_size
    report.pruned = _prune(target, moment.date(), days)
    log.warning("BEEVERFORGE_BACKUP_WRITTEN path=%s bytes=%d files=%d pruned=%d keep_days=%d",
                final, report.size, len(report.members), len(report.pruned), days)
    return report


def _say_the_keys(report: Report) -> None:
    """The keys are kept apart from what they seal (ADR-0070), and the run says so."""
    from beeverforge.memory import sealed

    folder = sealed.keys_dir()
    if (folder / "installation.id").is_file():
        report.skipped.append(f"the keys that seal conversations ({folder}): back them up apart, "
                              f"with a short life; without them the restored conversations do "
                              f"not open")


def _metrics(staged: Path, report: Report) -> None:
    from beeverforge.observability.metrics import NullMetricsSink
    from beeverforge.observability.registry import deployment_metrics_sink

    sink = deployment_metrics_sink()
    take = getattr(sink, "backup", None)
    if callable(take):
        take(staged / "metrics.sqlite")
        report.members.append("metrics.sqlite")
    elif isinstance(sink, NullMetricsSink):
        report.skipped.append("the metrics store (this deployment keeps none)")
    else:
        report.skipped.append(f"the metrics store ({type(sink).__name__} has its own point-in-time "
                              f"backup; this one cannot take it)")
        log.warning("BEEVERFORGE_BACKUP_METRICS_SKIPPED kind=%s - the store offers no backup the "
                    "core can take", type(sink).__name__)


def _product_state(tar: tarfile.TarFile, projects, report: Report) -> None:
    """Each product's state directory once, and each registry project's memory directory: every
    regular file but the derived ones."""
    from beeverforge.paths import product_state_dir, project_memory_dir
    from beeverforge.product.key import product_key, product_slug

    seen: set[str] = set()
    for project in projects:
        key = product_key(project)
        if key not in seen:
            seen.add(key)
            _tree(tar, Path(product_state_dir(key)), f"products/{product_slug(key)}", report)
        _tree(tar, Path(project_memory_dir(project)), f"memory/{project.name}", report)


def _tree(tar: tarfile.TarFile, root: Path, arc: str, report: Report) -> None:
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if (not path.is_file() or path.is_symlink() or path.name.endswith(".lock")
                or DERIVED.intersection(relative.parts)):
            continue
        name = f"{arc}/{relative.as_posix()}"
        tar.add(path, arcname=name, recursive=False)
        report.members.append(name)


def _prune(target: Path, today: date, days: int) -> list[str]:
    """Delete the archives of this program older than `days`. Only a file named as this module
    names its own is ever touched."""
    gone: list[str] = []
    for path in sorted(target.iterdir()):
        found = _NAME.match(path.name)
        if not found or not path.is_file():
            continue
        if today - date.fromisoformat(found.group(1)) >= timedelta(days=days):
            path.unlink()
            gone.append(path.name)
    return gone
