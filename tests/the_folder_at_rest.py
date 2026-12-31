"""The files under a folder, read when nothing is still writing there.

An answer through a card's door schedules the board's publication. It opens the same metrics store
a moment later and takes the store's -shm and -wal with it when it closes, so a list made meanwhile
names a file that is gone when it is opened. Every test that reads a deployment's whole folder lists
it here, so the wait is in one place and one test holds it
(`test_production_is_approved_by_the_person_signed_in`)."""

from __future__ import annotations

from pathlib import Path

from beeverforge.observability import board_publication

#: How long a publication may take on the most loaded machine. Past it the read fails, by name: a
#: folder listed while the store is still open is the chance failure this module exists to end.
LONGEST = 120.0


def _its_publications_have_ended() -> None:
    """Wait for what the publication worker holds now. NOT `board_publication.drain`, which gives up
    after ten seconds with a line in the log: right for a process that is ending, not for a read
    that is only true afterwards."""
    worker = board_publication._worker
    if worker is None:
        return
    try:
        worker.submit(lambda: None).result(timeout=LONGEST)
    except TimeoutError:
        raise AssertionError(f"the board's publication had not ended after {LONGEST:.0f} s, so the "
                             "folder is not at rest and was not read") from None


def files_at_rest(*roots: Path) -> list[Path]:
    """Every file under `roots`, listed once the board's publication has ended, and the one of the
    requirements that it schedules behind itself as it ends: hence twice."""
    _its_publications_have_ended()
    _its_publications_have_ended()
    return sorted(path for root in roots for path in root.rglob("*") if path.is_file())
