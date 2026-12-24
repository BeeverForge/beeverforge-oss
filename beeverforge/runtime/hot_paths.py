"""The paths a repository changes most, learned from its history (#1304, part c).

With a lane above one the hold of #1304 part a compares the paths a card is predicted to touch;
what a prediction misses is still missed. The knowledge refresh (after a merge and on its schedule)
records the paths changed in at least a set share of the last N kept changes of the base branch —
the numbers, filters and settings of `observability/lane_history.py` — deterministic, no model, any
language and nothing to declare. A card is taken to touch the hot paths of the directories it
predicts, so two cards in one directory meet on the file most changes pass through. A repository
with too little history has none, and a history that cannot be read gives none and says so; neither
is ever a refusal, and the hold of (a) stands alone. The scan reads the record, and the board shows
the hot paths and how many cards waited behind each. A project with one lane reads and computes
nothing here.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.namespace import _state_dir

log = logging.getLogger("beeverforge.hot_paths")

#: The record's status words: kept, too short to have any, unread, no code yet, or not asked
#: (one lane, or `hold_overlap: false`).
KEPT = "kept"
TOO_SHORT = "too-short"
UNREAD = "unread"
NO_CODE = "no-code"
OFF = "off"
#: What a project with no record reads as.
NONE = "none"


def _name(project) -> str:
    return str(getattr(project, "name", project) or "")


def record_path(project) -> Path:
    """Where `record_for` keeps one project's hot paths, in the state directory the worker and the
    core share (as `runtime/lanes.py` keeps the lane record)."""
    return _state_dir() / "hot_paths" / f"{_name(project)}.json"


def _empty(status: str, why: str, settings) -> dict:
    return {"status": status, "paths": [], "changes": 0, "needed": settings.min_changes,
            "settings": settings.as_dict(), "why": why}


def of_changes(changes, *, settings=None) -> dict:
    """The record's answer for `changes` — each change's paths, any order. Pure and deterministic:
    fewer than `min_changes` is too short with none; else the paths changed in at least
    `hot_share` of them, sorted."""
    from beeverforge.observability import lane_history

    limits = settings or lane_history.settings()
    ch = [set(c) for c in changes]
    n = len(ch)
    if n < limits.min_changes:
        return _empty(TOO_SHORT,
                      f"only {n} change(s), fewer than {limits.min_changes} needed", limits)
    return {"status": KEPT, "paths": lane_history.hot_paths_in(ch, settings=limits),
            "changes": n, "needed": limits.min_changes, "settings": limits.as_dict(), "why": ""}


_REASONS = {
    "no_commits": "the repository has no commits yet",
    "not_repo": "it is not a git repository",
    "git_missing": "git is not on this machine's PATH",
}


def of_repository(repo, *, branch: str = "", settings=None) -> dict:
    """What the history of the repository at `repo` says. Never raises: too short or unreadable is
    a record with `paths` empty and `why` said."""
    from beeverforge.observability import lane_history

    limits = settings or lane_history.settings()
    kept, (key, cause) = lane_history.kept_changes(repo, branch=branch, settings=limits)
    if kept is None:
        why = cause or _REASONS.get(key, "") or "the history could not be read"
        return _empty(UNREAD, why, limits)
    return of_changes(kept, settings=limits)


def write(project, said: dict) -> None:
    """Keep `said` as the project's hot-path record. NEVER RAISES: a record that could not be
    written costs the record, said in the log, and never the refresh that made it."""
    path = record_path(project)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({**said, "at": datetime.now(UTC).isoformat()}, sort_keys=True))
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("the hot paths of %s could not be recorded (%s)", _name(project), exc)


def read(project) -> dict:
    """The record `write` last left for `project` — `paths` empty with a status and `why` when
    none was kept, or when the record cannot be read. Never raises, never a refusal."""
    path = record_path(project)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"status": NONE, "paths": [], "changes": 0, "needed": 0, "settings": {}, "why": ""}
    except (OSError, ValueError) as exc:
        log.warning("the hot-path record of %s could not be read (%s)", _name(project), exc)
        return {"status": UNREAD, "paths": [], "changes": 0, "needed": 0, "settings": {},
                "why": str(exc)[:160]}
    if not isinstance(data, dict):
        log.warning("the hot-path record of %s is not an object", _name(project))
        return {"status": UNREAD, "paths": [], "changes": 0, "needed": 0, "settings": {},
                "why": "the record is not an object"}
    paths = [str(p) for p in (data.get("paths") or []) if str(p).strip()]
    return {"status": str(data.get("status") or ""), "paths": list(dict.fromkeys(paths)),
            "changes": int(data.get("changes") or 0), "needed": int(data.get("needed") or 0),
            "settings": data.get("settings") if isinstance(data.get("settings"), dict) else {},
            "why": str(data.get("why") or ""), "at": str(data.get("at") or "")}


def settings_in_force():
    """The settings the record is made with: the history reading's own (`lane_history.settings`)."""
    from beeverforge.observability import lane_history

    return lane_history.settings()


def _checkout_of(project) -> Path:
    """The checkout to read: the local path as it is, or the refresh's own cached checkout of a
    clone URL (synced only when it is not there yet, as the knowledge refresh syncs it)."""
    from beeverforge import gitowner
    from beeverforge.factory import looks_like_a_clone_url, resolve_repo_path

    raw = str(getattr(project, "repo_path", "") or "").strip()
    if not looks_like_a_clone_url(raw):
        return resolve_repo_path(project)
    from beeverforge.knowledge import rounds
    from beeverforge.runtime.repo_cache import RepoCache

    cache = RepoCache()
    served = cache.root / rounds.cache_key(_name(project))
    if gitowner.is_repository(served):
        return served
    from beeverforge.adapters.forge.registry import clone_url_for
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.loader import load_manifest_base_branch

    repo_id = ((project.forge.repo if getattr(project, "forge", None) else None)
               or (project.tracker.repo if getattr(project, "tracker", None) else None) or "")
    token = forge_token_for(project) or deployment_forge_token(project) or ""
    url = clone_url_for(project, repo_id, token=token)
    path = cache.sync(rounds.cache_key(_name(project)), url,
                      load_manifest_base_branch(project, default=""))
    if path is None:
        raise RuntimeError("its code repository could not be checked out")
    return path


def _say(name: str, said: dict) -> None:
    if said["status"] == KEPT:
        log.info("BEEVERFORGE_HOT_PATHS %s: %d hot path(s) in %d change(s)", name,
                 len(said["paths"]), said["changes"])
    elif said["status"] in (TOO_SHORT, NO_CODE):
        log.info("BEEVERFORGE_HOT_PATHS_NONE %s: %s", name, said["why"])
    elif said["status"] == UNREAD:
        log.warning("BEEVERFORGE_HOT_PATHS_UNREAD %s: %s", name, said["why"])


def record_for(project, *, checkout=None, branch: str = "", settings=None) -> str:
    """Learn and keep `project`'s hot paths from its history. Nothing is read or computed with one
    lane, or with `hold_overlap: false`. NEVER RAISES: too short or unreadable is a record with no
    paths and its cause said in the log and the record; the hold of (a) stands alone."""
    from beeverforge.contracts.project import before_its_code
    from beeverforge.runtime import lanes, overlap

    try:
        if not overlap.is_on(project, lanes.lane_of(project)):
            return OFF
    except Exception as exc:  # noqa: BLE001 — a lane not known is the default, one
        log.info("BEEVERFORGE_HOT_PATHS_NONE %s: the lane could not be read (%s)", _name(project),
                 str(exc)[:120])
        return OFF
    name = _name(project)
    limits = settings or settings_in_force()
    try:
        if before_its_code(project):
            said = _empty(NO_CODE, "the project has no code repository yet", limits)
        else:
            repo = Path(checkout) if checkout is not None else _checkout_of(project)
            declared = branch
            if not declared:
                try:
                    from beeverforge.loader import load_manifest_base_branch

                    declared = load_manifest_base_branch(project, default="")
                except Exception as exc:  # noqa: BLE001 — no named base is the default branch
                    log.info("BEEVERFORGE_HOT_PATHS_BASE %s: no named base branch (%s)",
                             name, str(exc)[:120])
                    declared = ""
            said = of_repository(repo, branch=declared, settings=limits)
        write(project, said)
        _say(name, said)
        return said["status"]
    except Exception as exc:  # noqa: BLE001 — learning hot paths is never a refusal
        said = _empty(UNREAD, str(exc)[:160] or type(exc).__name__, limits)
        write(project, said)
        _say(name, said)
        return UNREAD


def is_derived(path: str, derived) -> bool:
    """Whether `path` is a path the project declared as a derived file (#1303)."""
    from beeverforge.orchestrator.validation import _touches

    clean = str(path).strip().replace("\\", "/").strip("/")
    return any(_touches(clean, str(pattern).strip().strip("/")) for pattern in derived or ())


def _directory_of(path: str) -> tuple[str, bool]:
    clean = str(path).strip().replace("\\", "/")
    if clean.endswith("/"):
        return clean.strip("/"), True
    clean = clean.strip("/")
    return (clean.rsplit("/", 1)[0] if "/" in clean else ""), False


def in_predicted_directories(paths, hot) -> tuple[str, ...]:
    """The hot paths of the directories `paths` predicts: a file's own directory (the root for a
    file at the repository's root), or a predicted directory and what is under it."""
    dirs = [_directory_of(p) for p in paths]
    out = []
    for h in hot:
        clean = str(h).strip().replace("\\", "/").strip("/")
        if not clean:
            continue
        parent, _ = _directory_of(clean)
        for directory, is_dir in dirs:
            if (is_dir and (clean == directory or clean.startswith(directory + "/"))) or \
                    (not is_dir and parent == directory):
                out.append(clean)
                break
    return tuple(dict.fromkeys(out))


def touching(prediction, hot, *, derived=()):
    """`prediction` with the hot paths of the directories it predicts added; a derived path is
    never added (#1303), hot or not."""
    from beeverforge.areas import Prediction

    if getattr(prediction, "kind", "") != "paths" or not prediction.values or not hot:
        return prediction
    usable = [h for h in hot if not is_derived(str(h), derived)]
    got = in_predicted_directories(prediction.values, usable)
    if not got:
        return prediction
    return Prediction("paths", tuple(dict.fromkeys([*got, *prediction.values])))
