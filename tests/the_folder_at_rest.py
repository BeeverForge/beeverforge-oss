"""The files under a folder, read when nothing is still writing there.

An answer through a card's door schedules the board's publication. It opens the same metrics store
a moment later and takes the store's -shm and -wal with it when it closes, so a list made meanwhile
names a file that is gone when it is opened. Every test that reads a deployment's whole folder lists
it here, so the wait is in one place and one test holds it
(`test_production_is_approved_by_the_person_signed_in`)."""

from __future__ import annotations

from pathlib import Path

from beeverforge.observability import board_publication


def files_at_rest(*roots: Path) -> list[Path]:
    """Every file under `roots`, listed once the board's publication has ended, and the one of the
    requirements that it schedules behind itself as it ends: hence twice."""
    board_publication.drain()
    board_publication.drain()
    return sorted(path for root in roots for path in root.rglob("*") if path.is_file())
