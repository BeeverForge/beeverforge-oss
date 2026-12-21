"""What a second and a third lane would have given, read from a repository's history (#1304, b).

THE METHOD IS THE ISSUE'S OWN SCRIPT. It reads the last 150 first-parent changes of the repository
the platform serves for a project, leaving out the changes of dependency and translation bots,
empty changes, and changes of more than 40 files. The files of each change are compared with those
of the next one and the one after, as the script does, and a hot path is a file changed in at least
10% of the changes. Fewer than 40 changes is too little history, which is said and is never an
error. It is deterministic, calls no model, works for any language, and runs no command from the
repository: one `git log` with each change's names against its first parent, through
`gitowner.run_git` as the repository's owner, hooks off and with no external diff. It reads the
base branch (a named one, else `origin/HEAD`, else `main` or `master`; `HEAD` only when the
repository names no default branch), and a project registered by clone URL reads only a checkout
already on disk — it never fetches or asks for a token.

THE PLAIN WORDS ARE THE POINT. For an operator deciding whether to raise a project's `lane`: how
many of the neighbouring pairs hold share a file, how often a second lane would have waited on the
change before it, and how often a third lane would have waited on one of the two before it — with
hot paths also counted apart, because part (c) of the issue is where they are handled.

READ-ONLY AND ALWAYS AN ANSWER. A history too short, a repository that is missing or cannot be
read, a project with no code yet: each is a block with `readable`/`enough` false and a sentence in
the project's language, never an exception. Only the two operator surfaces read it — the command
(`beeverforge autonomy`) and the panel (`/api/metrics`'s autonomy block) — and both through
`reading`, so they cannot disagree. No factory path reads it, and a project with one lane runs
exactly as it did.
"""

from __future__ import annotations

import copy
import logging
import os
import re
import subprocess
import time
from collections import Counter
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import NamedTuple

from beeverforge import gitowner, gitpin
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.lanes.history")

#: Dependency and translation bots, as the issue's script names them in the author of a change.
BOT = re.compile(r"dependabot|renovate|\[bot\]|github-actions|weblate|translat", re.I)

#: How many changes the reading keeps: the last 150 of the base branch (the script's `want`).
ENV_CHANGES = "BEEVERFORGE_LANE_HISTORY_CHANGES"
DEFAULT_CHANGES = 150
#: How many first-parent commits are looked at to find those changes (the script's `-n 400`).
ENV_LOOK_BACK = "BEEVERFORGE_LANE_HISTORY_LOOK_BACK"
DEFAULT_LOOK_BACK = 400
#: A change of more files than this is left out (the script's `len(files) <= 40`).
ENV_MAX_FILES = "BEEVERFORGE_LANE_HISTORY_MAX_FILES"
DEFAULT_MAX_FILES = 40
#: Fewer changes than this is too little history (the script's `if n < 40`).
ENV_MIN_CHANGES = "BEEVERFORGE_LANE_HISTORY_MIN_CHANGES"
DEFAULT_MIN_CHANGES = 40
#: A hot path is a file changed in this share of the changes (the script's `0.10`).
ENV_HOT_SHARE = "BEEVERFORGE_LANE_HOT_SHARE"
DEFAULT_HOT_SHARE = 0.10

#: How many hot paths travel in the block; the rest are counted (`hot_more`). The release path of a
#: hundred-file repository is not made into a payload by this reading.
HOT_LIST_CAP = 20

#: One git call of the reading may take this long; past it the history cannot be read and says so.
GIT_TIMEOUT = 60

#: How long one reading is kept before the panel asks git again: a reading is a snapshot of the
#: repository's history, not a live gauge, and the panel asks for it on every metrics read.
READING_TTL_S = 60.0
#: One entry per project, checkout, branch, language and settings this process has read; bounded
#: by the registry's projects and their checkouts, never by requests.
_READINGS: BoundedDict[tuple, tuple[float, dict]] = BoundedDict(128)
_clock = time.monotonic

_METRIC_KEYS = ("pairs", "pairs_shared", "file", "file_without_hot", "second_lane",
                "second_lane_changes", "second_lane_waiting", "third_lane", "third_lane_changes",
                "third_lane_waiting", "second_lane_without_hot", "third_lane_without_hot",
                "hot", "files")


class Settings(NamedTuple):
    """The numbers of the reading, each the script's own by default and each a deployment setting.
    `changes` is how many kept changes the last part of the base branch is read over; `look_back`
    how many first-parent commits are examined to find them; `max_files` the largest change kept;
    `min_changes` the least history that is not too short; `hot_share` the share of the changes a
    file must be in to be a hot path. A project that wants other numbers changes the environment
    variable named beside each default."""

    changes: int = DEFAULT_CHANGES
    look_back: int = DEFAULT_LOOK_BACK
    max_files: int = DEFAULT_MAX_FILES
    min_changes: int = DEFAULT_MIN_CHANGES
    hot_share: float = DEFAULT_HOT_SHARE

    def as_dict(self) -> dict:
        return {"changes": self.changes, "look_back": self.look_back,
                "max_files": self.max_files, "min_changes": self.min_changes,
                "hot_share": self.hot_share}


def _int_setting(name: str, default: int, *, low: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        log.warning("%s=%r is not a whole number — %s is used", name, raw[:40], default)
        return default
    if value < low:
        log.warning("%s=%r is below %d — %s is used", name, raw[:40], low, default)
        return default
    return value


def _share_setting(name: str, default: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        log.warning("%s=%r is not a number — %s is used", name, raw[:40], default)
        return default
    if value != value or not 0.0 <= value <= 1.0:
        log.warning("%s=%r is not a share between 0 and 1 — %s is used", name, raw[:40], default)
        return default
    return value


def _settings_from_env() -> Settings:
    return Settings(
        changes=_int_setting(ENV_CHANGES, DEFAULT_CHANGES, low=1),
        look_back=_int_setting(ENV_LOOK_BACK, DEFAULT_LOOK_BACK, low=1),
        max_files=_int_setting(ENV_MAX_FILES, DEFAULT_MAX_FILES, low=1),
        min_changes=_int_setting(ENV_MIN_CHANGES, DEFAULT_MIN_CHANGES, low=0),
        hot_share=_share_setting(ENV_HOT_SHARE, DEFAULT_HOT_SHARE))


def settings() -> Settings:
    """The reading's settings as the environment stands now: each the script's default unless its
    `BEEVERFORGE_LANE_HISTORY_*` variable names another, and a value that does not read as its
    shape is the default, said in the log."""
    return _settings_from_env()


def forget_readings() -> None:
    """Drop the cached readings, so the next call reads its repository again."""
    _READINGS.clear()


# ── what it says ────────────────────────────────────────────────────────────────────────────────

def _say(key: str, language, **params: object) -> str:
    from beeverforge.techlead import voice

    return voice.say(voice.LANE_HISTORY, key, language, **params)


def _labels(language) -> dict:
    return {key: _say(f"label.{key}", language)
            for key in ("title", "second", "third", "hot", "changes", "file")}


def _said(project: str, language, headline: str, **more: str) -> dict:
    return {"title": _say("title", language, project=project), "headline": headline,
            "second": more.get("second", ""), "third": more.get("third", ""),
            "hot": more.get("hot", ""), "without_hot": more.get("without_hot", ""),
            "labels": _labels(language)}


def _empty_metrics() -> dict:
    return {**{key: 0 for key in _METRIC_KEYS}, "hot_paths": [], "hot_more": 0}


def _too_short(project: str, n: int, language, settings: Settings) -> dict:
    return {"project": project, "readable": True, "enough": False, "reason": "too_short",
            "changes": n, "needed": settings.min_changes, "settings": settings.as_dict(),
            **_empty_metrics(),
            "said": _said(project, language, _say("too_short", language, changes=n,
                                                  needed=settings.min_changes))}


def _unreadable(name: str, language, key: str, *, settings: Settings, cause: str = "",
                **params: object) -> dict:
    if key == "unread":
        headline = _say("unread", language, cause=cause or "it could not be read")
    else:
        if key == "no_project":
            params.setdefault("project", name)
        headline = _say(key, language, **params)
    return {"project": name, "readable": False, "enough": False, "reason": "unread",
            "changes": 0, "needed": settings.min_changes, "settings": settings.as_dict(),
            **_empty_metrics(), "said": _said(name, language, headline)}


# ── the arithmetic over the changes, pure ───────────────────────────────────────────────────────

def _pct(hits: int, total: int) -> int:
    return 100 * hits // total if total else 0


def _share_text(share: float, language) -> str:
    text = f"{share * 100:g}"
    return text.replace(".", ",") if (language or "").lower().startswith("pt") else text


def from_changes(changes: Sequence[Collection[str]], *, project: str = "", language=None,
                 settings: Settings | None = None) -> dict:
    """The block for `changes` — each change's paths, in chronological order, oldest first. Pure:
    the same changes always give the same block. A list shorter than `min_changes` is too short
    and says so."""
    limits = settings or _settings_from_env()
    ch = [set(c) for c in changes]
    n = len(ch)
    if n < limits.min_changes:
        return _too_short(project, n, language, limits)

    counts = Counter(path for files in ch for path in files)
    hot = {path for path, count in counts.items()
           if limits.hot_share > 0 and count >= limits.hot_share * n}
    without_hot = [files - hot for files in ch]
    pairs = [(i, i + gap) for gap in (1, 2) for i in range(n - gap)]

    def shared(sets: list[set[str]], which: list[tuple[int, int]]) -> int:
        return sum(1 for i, j in which if sets[i] & sets[j])

    file_hits, pair_count = shared(ch, pairs), len(pairs)
    file_nohot = shared(without_hot, pairs)

    def waits(sets: list[set[str]], reach: int) -> tuple[int, int]:
        if reach == 1:
            return sum(1 for i in range(1, n) if sets[i] & sets[i - 1]), max(0, n - 1)
        return (sum(1 for i in range(2, n) if sets[i] & (sets[i - 1] | sets[i - 2])),
                max(0, n - 2))

    second_waiting, second_changes = waits(ch, 1)
    third_waiting, third_changes = waits(ch, 2)
    second_nohot, _ = waits(without_hot, 1)
    third_nohot, _ = waits(without_hot, 2)
    file_pct, file_nohot_pct = _pct(file_hits, pair_count), _pct(file_nohot, pair_count)
    second_pct, third_pct = _pct(second_waiting, second_changes), _pct(third_waiting, third_changes)
    second_nohot_pct, third_nohot_pct = _pct(second_nohot, second_changes), _pct(
        third_nohot, third_changes)

    hot_rows = sorted(((path, count) for path, count in counts.items() if path in hot),
                      key=lambda pair: (-pair[1], pair[0]))
    hot_paths = [{"path": path, "changes": count} for path, count in hot_rows[:HOT_LIST_CAP]]
    hot_more = max(0, len(hot_rows) - HOT_LIST_CAP)
    share_pct = _share_text(limits.hot_share, language)
    if hot_rows:
        named = ", ".join(f"{path} ({count})" for path, count in hot_rows[:3])
        if len(hot_rows) > 3:
            named += _say("hot.more", language, n=len(hot_rows) - 3)
        hot_said = _say("hot", language, hot=len(hot_rows), files=len(counts), share=share_pct,
                        names=named)
    else:
        hot_said = _say("hot.none", language, share=share_pct)
    said = _said(
        project, language,
        _say("headline", language, changes=n, pairs=pair_count, shared=file_hits, file=file_pct),
        second=_say("second", language, waiting=second_waiting, total=second_changes,
                    pct=second_pct),
        third=_say("third", language, waiting=third_waiting, total=third_changes, pct=third_pct),
        hot=hot_said,
        without_hot=_say("without_hot", language, file=file_nohot_pct, second=second_nohot_pct,
                         third=third_nohot_pct))
    return {"project": project, "readable": True, "enough": True, "reason": "",
            "changes": n, "needed": limits.min_changes, "settings": limits.as_dict(),
            "pairs": pair_count, "pairs_shared": file_hits,
            "file": file_pct, "file_without_hot": file_nohot_pct,
            "second_lane": second_pct, "second_lane_changes": second_changes,
            "second_lane_waiting": second_waiting,
            "third_lane": third_pct, "third_lane_changes": third_changes,
            "third_lane_waiting": third_waiting,
            "second_lane_without_hot": second_nohot_pct,
            "third_lane_without_hot": third_nohot_pct,
            "hot": len(hot_rows), "files": len(counts),
            "hot_paths": hot_paths, "hot_more": hot_more, "said": said}


def hot_paths_in(changes: Sequence[Collection[str]], *,
                 settings: Settings | None = None) -> list[str]:
    """The hot paths of `changes` — each path changed in at least `hot_share` of them, sorted.
    The same threshold and the same settings as `from_changes`, shared by the factory's hot-path
    record (#1304 part c) so the reading and the hold cannot disagree."""
    limits = settings or _settings_from_env()
    ch = [set(c) for c in changes]
    n = len(ch)
    if not n or limits.hot_share <= 0:
        return []
    counts = Counter(path for files in ch for path in files)
    return sorted(path for path, count in counts.items()
                  if count >= limits.hot_share * n)


# ── the git read of a served repository ─────────────────────────────────────────────────────────

def _git_said(done: subprocess.CompletedProcess) -> str:
    err = done.stderr if isinstance(done.stderr, str) else ""
    out = done.stdout if isinstance(done.stdout, str) else ""
    words = " ".join(((err or out) or "").split())
    return words[:160] or (f"git exited {done.returncode}" if done.returncode else "")


def _run(repo: Path | str, args: Sequence[str]) -> tuple[str | None, tuple[str, str]]:
    """`(output, (cause key, cause text))` of one git read through the platform's own helper:
    as the repository's owner with its scrubbed environment, hooks off, quoting off."""
    try:
        done = gitowner.run_git(
            repo, list(args),
            options=[*gitpin.HOOKLESS, "-c", "core.quotePath=false"], timeout=GIT_TIMEOUT)
    except gitowner.Refused as exc:
        return None, ("unread", str(exc))
    except subprocess.TimeoutExpired:
        return None, ("unread", f"git did not finish in {GIT_TIMEOUT}s")
    except FileNotFoundError as exc:
        return None, ("git_missing", str(exc))
    except (OSError, subprocess.SubprocessError) as exc:
        return None, ("unread", str(exc))
    if done.returncode != 0:
        said = _git_said(done)
        if gitowner._no_commits_yet(repo, said):
            return None, ("no_commits", "")
        if not gitowner.is_repository(repo):
            return None, ("not_repo", "")
        return None, ("unread", said)
    return done.stdout or "", ("", "")


def _refs_dirs(repo: Path | str) -> tuple[Path, ...]:
    """The `.git` directories holding the repository's refs, its own and a linked worktree's
    common one, without running git."""
    try:
        found = gitowner._repository_at(str(repo))
    except OSError:
        return ()
    if not found:
        return ()
    git_dir = found[1]
    dirs = [git_dir]
    try:
        common = (git_dir / "commondir").read_text(encoding="utf-8").strip()
    except OSError:
        common = ""
    if common:
        path = Path(common)
        if not path.is_absolute():
            path = (git_dir / path).resolve()
        if path not in dirs:
            dirs.append(path)
    return tuple(dirs)


def _ref_value(dirs: Sequence[Path], ref: str) -> str:
    """What `ref` names in `dirs`: a loose ref's text, else its `packed-refs` entry, else `""`."""
    for directory in dirs:
        try:
            text = (directory / ref).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if text:
            return text
    for directory in dirs:
        try:
            lines = (directory / "packed-refs").read_text(encoding="utf-8",
                                                          errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            if not line or line.startswith(("#", "^")):
                continue
            sha, _, name = line.partition(" ")
            if name.strip() == ref:
                return sha
    return ""


def _base_revision(repo: Path | str, branch: str = "") -> str:
    """The revision the reading starts from: a base branch the caller named, else the repository's
    own default branch (`refs/remotes/origin/HEAD`, else `main` or `master`), never whichever
    branch happens to be checked out. `HEAD` only when the repository names no default branch."""
    dirs = _refs_dirs(repo)
    if branch:
        if branch.startswith("refs/"):
            return branch
        if _ref_value(dirs, f"refs/remotes/origin/{branch}"):
            return f"refs/remotes/origin/{branch}"
        if _ref_value(dirs, f"refs/heads/{branch}"):
            return f"refs/heads/{branch}"
        return branch
    origin_head = _ref_value(dirs, "refs/remotes/origin/HEAD")
    if origin_head.startswith("ref:"):
        target = origin_head.split(":", 1)[1].strip()
        for prefix in ("refs/remotes/origin/", "refs/heads/"):
            if not target.startswith(prefix):
                continue
            name = target[len(prefix):]
            if _ref_value(dirs, f"refs/remotes/origin/{name}"):
                return f"refs/remotes/origin/{name}"
            if _ref_value(dirs, f"refs/heads/{name}"):
                return f"refs/heads/{name}"
            return target
    for name in ("main", "master"):
        if _ref_value(dirs, f"refs/heads/{name}"):
            return f"refs/heads/{name}"
    return "HEAD"


def _kept_changes(repo: Path | str, limits: Settings,
                  branch: str = "") -> tuple[list[set[str]] | None, tuple[str, str]]:
    """The last `changes` kept changes of the base branch's first-parent history, newest first, or
    `(None, cause)` when git could not be read. One `git log` gives each commit's changed names
    against its first parent, so a reading is one read of git and not one call per commit."""
    rev = _base_revision(repo, branch)
    out, why = _run(repo, ["log", rev, "--first-parent", "-m", "--name-only",
                           "--no-renames", "--no-ext-diff", "--no-color", "-z",
                           "--format=%x1e%H|%P|%an%x1f", f"--max-count={limits.look_back}"])
    if out is None:
        return None, why
    kept: list[set[str]] = []
    for chunk in out.split("\x1e")[1:]:
        if len(kept) >= limits.changes:
            break
        header, _, rest = chunk.partition("\x1f")
        parts = header.split("|", 2)
        if len(parts) < 3:
            continue
        _sha, parents, author = parts
        if not parents.strip() or BOT.search(author):
            continue
        if rest.startswith("\x00\n"):
            rest = rest[2:]
        elif rest.startswith("\x00"):
            rest = rest[1:]
        files = {path for path in rest.split("\x00") if path}
        if 1 <= len(files) <= limits.max_files:
            kept.append(files)
    return kept, ("", "")


def kept_changes(repo: Path | str, *, branch: str = "",
                 settings: Settings | None = None) -> tuple[list[set[str]] | None,
                                                              tuple[str, str]]:
    """The last `settings.changes` kept changes of the base branch, newest first, or `(None,
    cause)` when git could not be read. The one git read the history reading and the hot-path
    record share (#1304 parts b and c)."""
    return _kept_changes(repo, settings or _settings_from_env(), branch)


def from_repository(repo: Path | str, *, project: str = "", language=None,
                    settings: Settings | None = None, branch: str = "") -> dict:
    """The block read from the repository at `repo`, from `branch` when named and otherwise from
    the repository's own default branch. Never raises for a history that is short or cannot be
    read: it answers with a sentence. `project` and `language` decide the sentences."""
    limits = settings or _settings_from_env()
    kept, (key, cause) = _kept_changes(repo, limits, branch)
    if kept is None:
        if key == "unread":
            log.warning("BEEVERFORGE_LANE_HISTORY_UNREAD project=%s (%s)", project, cause)
        return _unreadable(project, language, key, settings=limits, cause=cause)
    kept.reverse()
    return from_changes(kept, project=project, language=language, settings=limits)


# ── the one function both surfaces call ─────────────────────────────────────────────────────────

def reading(subject, *, language=None, repo_path: Path | str | None = None,
            settings: Settings | None = None) -> dict:
    """The reading for a registered project (a `Project`, or its name), from the checkout the
    platform serves for it. Never raises: a project that is unknown, has no code yet, or whose
    repository cannot be reached is a block with a sentence in `said.headline`."""
    limits = settings or _settings_from_env()
    if isinstance(subject, str):
        name = subject.strip()
        if not name:
            return _unreadable("", language, "no_project_any", settings=limits)
        try:
            from beeverforge.registry import ProjectRegistry

            project = ProjectRegistry().get(name)
        except KeyError:
            return _unreadable(name, language, "no_project", settings=limits, project=name)
        except Exception as exc:  # noqa: BLE001 — a registry read is an answer or a sentence
            log.warning("BEEVERFORGE_LANE_HISTORY_UNREAD project=%s (%s)", name, str(exc)[:160])
            return _unreadable(name, language, "unread", settings=limits, cause=str(exc)[:160])
    else:
        project = subject
        name = str(getattr(project, "name", "") or "")
    if language is None:
        language = getattr(project, "language", None)

    from beeverforge.contracts.project import NoCodeYet, before_its_code

    if before_its_code(project):
        return _unreadable(name, language, "no_code", settings=limits)
    try:
        if repo_path is not None:
            repo: Path | str = Path(repo_path)
        else:
            from beeverforge.factory import looks_like_a_clone_url

            raw = str(getattr(project, "repo_path", "") or "").strip()
            if looks_like_a_clone_url(raw):
                from beeverforge.runtime.repo_cache import RepoCache

                served = RepoCache().root / name
                if not gitowner.is_repository(served):
                    return _unreadable(name, language, "not_cached", settings=limits)
                repo = served
            else:
                from beeverforge.factory import resolve_repo_path

                repo = resolve_repo_path(project)
    except Exception as exc:  # noqa: BLE001 — never an error for a missing checkout
        log.warning("BEEVERFORGE_LANE_HISTORY_UNREAD project=%s (%s)", name, str(exc)[:160])
        if isinstance(exc, NoCodeYet):
            return _unreadable(name, language, "no_code", settings=limits)
        return _unreadable(name, language, "unread", settings=limits, cause=str(exc)[:160])
    branch = ""
    try:
        from beeverforge.loader import load_manifest_base_branch

        branch = load_manifest_base_branch(project, default="")
    except Exception as exc:  # noqa: BLE001 — a base branch nobody could name is the default
        log.warning("BEEVERFORGE_LANE_HISTORY_BRANCH project=%s (%s)", name, str(exc)[:160])
    key = (name, str(repo), branch, language, limits)
    now = _clock()
    hit = _READINGS.get(key)
    if hit is not None and now - hit[0] < READING_TTL_S:
        return copy.deepcopy(hit[1])
    try:
        got = from_repository(repo, project=name, language=language, settings=limits,
                              branch=branch)
    except Exception as exc:  # noqa: BLE001 — the reading is always an answer
        log.warning("BEEVERFORGE_LANE_HISTORY_UNREAD project=%s (%s)", name, str(exc)[:160])
        return _unreadable(name, language, "unread", settings=limits, cause=str(exc)[:160])
    _READINGS[key] = (now, copy.deepcopy(got))
    return got
