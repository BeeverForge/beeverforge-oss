"""Whether a project's code map is up to date with its code, as the last refresh round found it —
kept where every half of the deployment can read it, for the health answer (`GET /api/v1/health`).

WHY A RECORD, AND NOT A LOOK AT THE CHECKOUT. The question "is the map up to date with the code's
default branch" is answered against a checkout of that branch: the readers' own test
(`staleness.is_trustworthy`) hashes the files the map was made from, and "how many commits behind"
needs the commits. Those checkouts are the WORKER's (`RepoCache`, `<project>-knowledge`), on a
volume the core that serves the API does not mount; and an answer that cloned or fetched on every
poll would be load on the forge and a write into the cache for a read. So the refresh, which already
holds the checkout and the published map, says what it found, and the API reads that.

TWO READINGS A ROUND. At its start, before anything is rebuilt, the round reads the map that is
live against the code it has just checked out: a merge made outside the factory shows here as a
map that no longer matches, with how many commits it lacks and since when. At its end the round
says what it left. A round that dies in between leaves the first reading standing, which is the
truth: the map stayed behind.

COMMITS BEHIND ARE PROVENANCE, NOT THE TEST. A refresh that finds the map's content unchanged
publishes nothing, so `built_on` (the map's `source_commit`) stays on an older commit while the map
describes the newest one exactly — a commit that touched no mapped file moves nothing it says
(`staleness.is_stale` says why the commit comparison is never the freshness test). So `trusted` —
the readers' own judgement against the code at `head` — decides whether the map is up to date, and
`behind` says how far the code has moved since the map was made, for a person reading it.

SINCE WHEN. A map that stopped matching is stale since the oldest commit it lacks landed on the
branch (its committer date), or, when no commit tells it (an older generator after an upgrade),
since the first reading that found it so — kept across readings until one finds it trusted again.

NAMES NO FILE. The record holds commits, counts, times and a cause word — never a path of the
client's code — because it is read by a surface a monitor polls.
"""

from __future__ import annotations

import json
import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger("beeverforge.knowledge.freshness")

#: The record's file, in the project's journal directory (`paths.project_log_dir`) — the directory
#: compose mounts into the worker AND the core, so the one writes it and the other reads it.
RECORD_FILE = "knowledge-map.json"

#: What a reading may say about a map its readers would not be given, in one word each.
NO_MAP = "no-map"                  # nothing is published, or what is published cannot be read
OLDER_GENERATOR = "older-generator"  # made by an older release of the generator
CODE_MOVED = "code-moved"          # files it was made from changed, appeared or went
LINKS_BROKEN = "links-broken"      # a link it holds no longer resolves
UNJUDGED = "unjudged"              # the code could not be read to judge it
CAUSES = (NO_MAP, OLDER_GENERATOR, CODE_MOVED, LINKS_BROKEN, UNJUDGED)

#: The round's word when it read before changing anything.
READING = "reading"
#: The early answers of a refresh that keeps no map, recorded as such: "no map" is then a fact
#: about the project, not a reading nobody made.
NOT_KEPT = ("off", "no-context", "no-repo")

#: How long one git question of a reading may take. The reading is best-effort: past this the
#: count is unknown, never a guess.
_GIT_SECONDS = 30


def record_path(project) -> Path:
    from beeverforge.paths import project_log_dir

    return project_log_dir(project) / RECORD_FILE


def _git(checkout: Path, *args: str) -> str | None:
    """The output of one git question asked of `checkout`, hooks off; None when it failed."""
    from beeverforge import gitpin

    try:
        done = subprocess.run(["git", *gitpin.HOOKLESS, "-C", str(checkout), *args],
                              capture_output=True, text=True, timeout=_GIT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log.info("knowledge freshness: git %s could not be asked (%s)", args[0], exc)
        return None
    return done.stdout if done.returncode == 0 else None


def utc(when: object) -> datetime | None:
    """An ISO time as an aware UTC datetime, or None. A committer date carries its author's offset
    (`+01:00`), so two of them compare as text only by luck: every time kept here is UTC."""
    try:
        at = datetime.fromisoformat(str(when or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).astimezone(UTC)


def _behind(checkout: Path, built_on: str, head: str) -> tuple[int | None, str | None]:
    """`(commits, since)`: how many first-parent commits of the branch came after `built_on` up to
    `head`, and the committer date of the oldest of them, in UTC — `(0, None)` when none did, and
    `(None, None)` when the history cannot say (a map built on a commit this branch does not
    hold)."""
    if not built_on or not head:
        return None, None
    if built_on == head:
        return 0, None
    said = _git(checkout, "log", "--first-parent", "--format=%cI", f"{built_on}..{head}")
    if said is None:
        return None, None
    dates = [line.strip() for line in said.splitlines() if line.strip()]
    oldest = utc(dates[-1]) if dates else None
    return len(dates), (oldest.isoformat() if oldest else None)


def cause_of(bundle, checkout: Path) -> str:
    """The one word for why the readers would not be given `bundle` against `checkout`, asked in
    the order a reader's own test fails (`staleness.is_trustworthy`)."""
    from beeverforge.knowledge.staleness import generator_is_older, is_stale, orphan_links

    if bundle is None:
        return NO_MAP
    try:
        if generator_is_older(bundle.manifest):
            return OLDER_GENERATOR
        if is_stale(bundle, checkout):
            return CODE_MOVED
        if orphan_links(bundle, checkout):
            return LINKS_BROKEN
    except Exception as exc:  # noqa: BLE001 — a reading that could not judge says so
        log.info("knowledge freshness: the map could not be judged (%s)", exc)
    return UNJUDGED


def reading(bundle_dir: Path | None, checkout: Path, *, round_word: str, now: str,
            previous: dict | None = None, served_why: str | None = None) -> dict:
    """What the map at `bundle_dir` is against the code at `checkout`.

    `served_why` is the round's own judgement when it made one (`judged.why_not_served`: `""` when
    the readers are given the map) — taken as it is, so the files are not hashed twice; None asks
    the readers' test here."""
    from beeverforge.knowledge.bundle import read_bundle_dir
    from beeverforge.knowledge.staleness import is_trustworthy

    bundle = read_bundle_dir(Path(bundle_dir)) if bundle_dir is not None else None
    head = (_git(checkout, "rev-parse", "HEAD") or "").strip()
    branch = (_git(checkout, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()
    built_on = str(getattr(getattr(bundle, "manifest", None), "source_commit", "") or "")
    if served_why is not None and bundle is not None:
        trusted = not served_why
    else:
        trusted = is_trustworthy(bundle, checkout) if bundle is not None else False
    behind, behind_since = _behind(checkout, built_on, head)
    stale_since = None
    if not trusted:
        before = previous or {}
        kept = before.get("stale_since") if before.get("trusted") is False else None
        since = behind_since
        # A READING THAT WAS TRUSTED PROVES THE MAP MATCHED THE CODE AT ITS HEAD. A refresh that
        # finds nothing mapped has moved publishes nothing, so `built_on` can stay days behind
        # while the commits since touched only files the map does not cover; counting from
        # `built_on` would date a map that stopped matching a minute ago back to the first of
        # those commits, and answer `fail` at once. It went stale with a commit AFTER the head of
        # the last trusted reading, so that is where the oldest commit is looked for.
        # And when no commit came after that head (the same code, judged untrusted because the
        # generator was upgraded, or the round's own judgement changed), the map went stale
        # between that reading and this one: never earlier than the trusted reading itself.
        if before.get("trusted") is True and before.get("head"):
            _, after_trusted = _behind(checkout, str(before["head"]), head)
            since = after_trusted or before.get("read_at") or now
        stale_since = min(at for at in (utc(kept), utc(since), utc(now)) if at).isoformat()
    return {
        "round": round_word,
        "read_at": now,
        "branch": branch if branch != "HEAD" else "",
        "head": head,
        "built_on": built_on,
        "map_at": str(getattr(getattr(bundle, "manifest", None), "generated_at", "") or ""),
        "behind": behind,
        "behind_since": behind_since,
        "trusted": trusted,
        "cause": "" if trusted else cause_of(bundle, checkout),
        "stale_since": stale_since,
    }


def read(project) -> dict | None:
    """The last reading of `project`'s map — None when no round ever wrote one. RAISES when the
    record exists and cannot be read: "unknown" and "never read" are two different answers."""
    path = record_path(project)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    held = json.loads(text)
    if not isinstance(held, dict):
        raise ValueError("the knowledge map record is not an object")
    return held


def write(project, said: dict) -> None:
    """Keep `said` as the project's reading. NEVER RAISES: a record that could not be written costs
    the record — said in the log — and never the refresh that made it."""
    from beeverforge.util.filelock import replace_atomically

    path = record_path(project)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        replace_atomically(path, json.dumps(said, indent=2, sort_keys=True))
    except Exception as exc:  # noqa: BLE001 — the round's outcome stands
        log.warning("BEEVERFORGE_KNOWLEDGE_FRESHNESS_UNRECORDED project=%s (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])


def note(project, bundle_dir: Path | None, checkout: Path, *, round_word: str,
         served_why: str | None = None) -> None:
    """Read the map against the code and keep the reading. NEVER RAISES, like `write`: what the
    refresh does must not depend on whether it could be described."""
    try:
        try:
            previous = read(project)
        except Exception as exc:  # noqa: BLE001 — an unreadable record is replaced, not kept
            log.info("BEEVERFORGE_KNOWLEDGE_FRESHNESS_UNREAD project=%s (%s) — the record is "
                     "written again", getattr(project, "name", "?"), str(exc)[:160])
            previous = None
        now = datetime.now(UTC).isoformat()
        write(project, reading(bundle_dir, Path(checkout), round_word=round_word, now=now,
                               previous=previous, served_why=served_why))
    except Exception as exc:  # noqa: BLE001
        log.warning("BEEVERFORGE_KNOWLEDGE_FRESHNESS_UNRECORDED project=%s (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])


def note_not_kept(project, why: str) -> None:
    """The project keeps no map (`NOT_KEPT`): recorded, so the answer is a fact and not unknown."""
    write(project, {"round": why, "read_at": datetime.now(UTC).isoformat()})


__all__ = ["CAUSES", "CODE_MOVED", "LINKS_BROKEN", "NOT_KEPT", "NO_MAP", "OLDER_GENERATOR",
           "READING", "RECORD_FILE", "UNJUDGED", "cause_of", "note", "note_not_kept", "read",
           "reading", "record_path", "utc", "write"]
