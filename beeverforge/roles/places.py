"""WHERE A ROLE'S SESSION LIVES (ADR-0061): its records with the product, its ground with the cache.

Two lifetimes, so two places. What a conversation's session remembers, what was proposed in it and
what its tools did are the installation's state: they sit where the product's shared state already
does (`paths.product_state_dir`), which every half of a deployment mounts and nothing rebuilds. The
copy of the documents and the code the session reads is rebuilt at every turn from the checkouts the
product keeps: it sits beside them, where a file is a link and not a second copy.

THE GROUND'S PATH NEVER CHANGES for a conversation: a harness files its sessions under the directory
they ran in, and finds one again only from there.
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

from beeverforge.locks import Lock, lock_for
from beeverforge.paths import journal_stem, product_state_dir
from beeverforge.roles import at_rest

log = logging.getLogger("beeverforge.roles.places")

#: What a recorded proposal keeps when the conversation it came in is forgotten: which proposal it
#: was and what it became, with no word of the person's. The requirement it became is the product's.
_KEPT_OF_A_PROPOSAL = ("proposal", "requirement", "agreed_by", "at", "turn")


def shelf(project) -> Path:
    """What every conversation of one product shares: the proposals waiting for a yes, whoever gives
    it."""
    from beeverforge.product.key import product_key

    return product_state_dir(product_key(project)) / "roles"


#: How long a writer of a product's shared records waits for the one writing now. A write is a
#: line or a small file: a wait this long means a holder that is not coming back.
RECORD_LOCK_SECONDS = 60.0


def lock_of(path: Path) -> Lock:
    """The lock at `path`, a file under a product's shared state, taken through the port. Its
    identity is the path from the product's folder on, not from the journal root: two hosts may
    mount that root at different places and must still take one lock (`product/semaphore.py`)."""
    parts = Path(path).parts
    key = "/".join(parts[parts.index("_products"):]) if "_products" in parts else ""
    return lock_for(path, key=key)


def home(project, conversation: str) -> Path:
    """One conversation's own: the harness's home, what was shown in it, what its tools did."""
    return shelf(project) / "conversations" / journal_stem(conversation)


def role_home(project, role: str) -> Path:
    """A role's own home (the tech lead's): beside the conversations' folder and never in it.

    A person names a conversation, and a name that spelled the role's would land on the role's
    session. A folder of its own keeps the two apart by place, as `conversation.key_for` keeps them
    apart by name."""
    return shelf(project) / "roles" / journal_stem(role)


def ground(docs: str | Path, project, conversation: str) -> Path:
    """The directory one conversation's session runs in, beside the checkout `docs` it is made
    from."""
    return Path(docs).parent / f"{project.name}-sessions" / journal_stem(conversation)


def _ground_root(project, docs: str | Path | None) -> Path:
    """The folder every ground of one project sits in: beside the checkout `docs`, which is the
    repository cache's root unless a caller says another."""
    if docs is not None:
        return Path(docs).parent / f"{project.name}-sessions"
    from beeverforge.runtime.repo_cache import default_root

    return default_root() / f"{project.name}-sessions"


def deleting(project, conversation: str) -> None:
    """Said first by whoever deletes a conversation, before anything is erased: a turn of it that
    is running writes nothing more (`at_rest.deleting`)."""
    at_rest.deleting(home(project, conversation))


def forget(project, conversation: str, *, docs: str | Path | None = None) -> dict[str, int]:
    """EVERYTHING A ROLE'S SESSION KEPT OF ONE CONVERSATION, erased: its home, its ground, what it
    filed and its proposals. RAISES what the filesystem raises, after every other erasure ran."""
    went = {"home": 0, "ground": 0, "filed": 0, "proposals": 0}
    failed: Exception | None = None
    stem = journal_stem(conversation)
    at_rest.forget(home(project, conversation))
    for name, path in (("home", home(project, conversation)),
                       ("ground", _ground_root(project, docs) / stem),
                       ("filed", shelf(project) / "techlead-changes" / stem)):
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
                went[name] = 1
        except OSError as exc:
            failed = failed or exc
            log.warning("BEEVERFORGE_ROLE_SESSION_NOT_ERASED project=%s part=%s (%s)",
                        getattr(project, "name", "?"), name, str(exc)[:160])
    try:
        from beeverforge.roles import waiting

        went["proposals"] = waiting.forget(project, conversation)
        went["proposals"] += _forget_proposals(project, conversation)
    except OSError as exc:
        failed = failed or exc
        log.warning("BEEVERFORGE_ROLE_SESSION_NOT_ERASED project=%s part=proposals (%s)",
                    getattr(project, "name", "?"), str(exc)[:160])
    if failed is not None:
        raise failed
    return went


def _forget_proposals(project, conversation: str) -> int:
    """The product's proposals file, written again with this conversation's rows gone, under the
    lock every writer of it takes (`Desk._alone`). How many proposals it held."""
    from beeverforge.util.filelock import replace_atomically

    path = shelf(project) / "proposals.jsonl"
    if not path.is_file():
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with lock_of(path.parent / "proposals.lock").held(timeout=RECORD_LOCK_SECONDS):
        rows = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue    # a line a crash cut: nothing in it can be read, so nothing is kept
            if isinstance(row, dict):
                rows.append(row)
        mine = {int(r["proposal"]) for r in rows
                if r.get("conversation") == conversation and r.get("proposal")}
        recorded = {int(r["proposal"]) for r in rows
                    if r.get("proposal") and r.get("requirement")}
        kept = []
        for row in rows:
            number = int(row.get("proposal") or 0)
            if number not in mine:
                kept.append(row)
            elif number in recorded:
                kept.append({name: row[name] for name in _KEPT_OF_A_PROPOSAL if name in row}
                            | {"conversation": ""})
        if not mine:
            return 0
        replace_atomically(path, "".join(json.dumps(row, ensure_ascii=False, default=str) + "\n"
                                         for row in kept))
    return len(mine)


def forget_all(project) -> dict[str, int]:
    """Every conversation's session of one project's product, erased (`project forget`): the
    conversations' homes and the proposals, and the project's grounds. What a role keeps for ITSELF
    (the tech lead's home, beside `conversations/`) is not a conversation and stays."""
    went = {"homes": 0, "grounds": 0, "proposals": 0}
    folder = shelf(project) / "conversations"
    if folder.is_dir():
        went["homes"] = sum(1 for one in folder.iterdir() if one.is_dir())
        for one in folder.iterdir():
            at_rest.forget(one)
        shutil.rmtree(folder)
    grounds = _ground_root(project, None)
    if grounds.is_dir():
        went["grounds"] = sum(1 for one in grounds.iterdir() if one.is_dir())
        shutil.rmtree(grounds)
    shutil.rmtree(shelf(project) / "waiting", ignore_errors=True)
    path = shelf(project) / "proposals.jsonl"
    if path.is_file():
        went["proposals"] = sum(1 for line in path.read_text(encoding="utf-8", errors="replace")
                                .splitlines() if line.strip())
        path.unlink()
    return went


def why_no_session(project=None) -> str:
    """The sentence that says a role may not be a session here, or "" when it may: on a `worktree`
    box a job runs arbitrary code as the worker's user, so the session's folder is not private."""
    from beeverforge.runtime.temporal.io import default_sandbox

    if default_sandbox() != "worktree":
        return ""
    name = getattr(project, "name", "") or "this project"
    return (f"A role cannot be a session for {name} while jobs run in the `worktree` box "
            f"(BEEVERFORGE_SANDBOX): a job runs its code as the same user, on the same machine, "
            f"and could read a conversation or use its tools. Run jobs in the container box, or "
            f"keep the role classic.")
