"""How old is the code a new job is given, when jobs overlap on one repository? (#93)

Run:  .venv/bin/python tools/measure_how_long_a_key_is_held.py [--jobs 40] [--lanes 2,3,8]

`--jobs` cards wait, `--lanes` of them run at once, and each runs for 10 to 60 minutes (a fixed
seed) and then merges, so the base moves as every job ends. The time is virtual and everything else
is real: the repository cache syncs, the worktree box adds and removes each job's worktree, git
moves the base. A row is the oldest tree any job was handed, as the time since the base moved past
it, with one served place for the key (how it was before #93) and with the two it has.
"""

from __future__ import annotations

import argparse
import heapq
import logging
import random
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from beeverforge.adapters.sandbox.worktree import WorktreeSandbox  # noqa: E402
from beeverforge.runtime import repo_cache  # noqa: E402

TWO_PLACES = repo_cache.served_places


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", "-c", "user.name=m", "-c", "user.email=m@example.invalid", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def oldest_tree_served(lanes: int, jobs: int, where: Path,
                       *, seed: int = 93) -> tuple[float, float]:
    """`(the oldest tree a job was handed, the longest job)`, both in minutes."""
    draw = random.Random(seed)
    lengths = [draw.uniform(10, 60) for _ in range(jobs)]
    work, forge = where / "work", where / "forge.git"
    _git("init", "-q", str(work), cwd=where)
    _git("checkout", "-q", "-b", "main", cwd=work)
    _git("commit", "-q", "--allow-empty", "-m", "first", cwd=work)
    _git("clone", "-q", "--bare", str(work), str(forge), cwd=where)
    cache, box = repo_cache.RepoCache(root=where / "cache"), WorktreeSandbox(root=where / "boxes")
    passed: dict[str, float] = {}       # commit -> when the base moved past it
    oldest, now, running = 0.0, 0.0, []
    for number, length in enumerate(lengths):
        if len(running) == lanes:
            now, _, done = heapq.heappop(running)
            passed[_git("rev-parse", "HEAD", cwd=work)] = now
            _git("commit", "-q", "--allow-empty", "-m", f"merged at {now}", cwd=work)
            _git("push", "-q", str(forge), "main", cwd=work)
            box.cleanup(workspace=done)
        served = cache.sync("p", str(forge), "main")
        oldest = max(oldest, now - passed.get(_git("rev-parse", "HEAD", cwd=served), now))
        job = box.prepare(repo_path=served, base_branch="main", branch=f"beeverforge/{number}",
                          remote_url=str(forge))
        heapq.heappush(running, (now + length, number, job))
    return oldest, max(lengths)


def main() -> None:
    ask = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ask.add_argument("--jobs", type=int, default=40)
    ask.add_argument("--lanes", default="2,3,8")
    said = ask.parse_args()
    logging.disable(logging.WARNING)        # every held sync says so, on purpose
    print(f"{said.jobs} jobs of 10 to 60 minutes; the oldest tree a job was handed, in minutes")
    for lanes in (int(n) for n in said.lanes.split(",")):
        row = []
        for places in (lambda root, key: TWO_PLACES(root, key)[:1], TWO_PLACES):
            repo_cache.served_places = places
            with tempfile.TemporaryDirectory() as where:
                oldest, longest = oldest_tree_served(lanes, said.jobs, Path(where).resolve())
            row.append(oldest)
        print(f"{lanes} at once: {row[0]:6.0f} with one place, {row[1]:4.0f} with two "
              f"(the longest job ran {longest:.0f})")


if __name__ == "__main__":
    main()
