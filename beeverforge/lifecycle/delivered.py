"""What the merged change of a card delivered, read from the change itself (2026-12-13).

A READ, AND NOTHING ELSE: no promise is opened or closed here and no notice is told — those are the
door's (`lifecycle/loops.py`). It has two readers: the announcement of a delivery, which names the
documents and where each is read, and the green deploy after a merge, which invites nobody to try a
change that was only documents.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

log = logging.getLogger("beeverforge.lifecycle.delivered")


@dataclass(frozen=True)
class Delivered:
    """What the merged change of one card delivered: `documents` — each prose file it added or
    changed under a documentation folder, with the page where a person reads it at the merged
    commit ("" for none) — and whether it touched nothing else."""

    documents: dict[str, str]
    only_documents: bool


def what_a_change_delivered(project, card: str) -> Delivered | None:
    """What `card`'s merged change delivered, as THE CHANGE says it (`forge.changed_files`) — or
    None when it cannot be said: no pull request in the card's record, a forge that cannot list a
    change's files, a read that failed. Said in the log by name; a caller never reads None as "it
    delivered nothing" nor as "it delivered code". NEVER RAISES."""
    from beeverforge.adapters.forge import registry as forges
    from beeverforge.adapters.forge.base import REMOVED, changed_files_of, file_link_of
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.orchestrator.merge_policy import prose_only
    from beeverforge.runtime import endings

    name = getattr(project, "name", "?")
    try:
        history = endings.history_of(project, card)
        pr = next((str((row.facts or {}).get("pr_url") or "")
                   for row in reversed(getattr(history, "rows", ()) or ())
                   if (row.facts or {}).get("pr_url")), "")
        if not pr:
            log.info("BEEVERFORGE_DELIVERY_FILES_UNREAD [%s] %s — its record names no pull "
                     "request", name, card)
            return None
        forge = forges.build_forge(project, token=forge_token_for(project)
                                   or deployment_forge_token(project))
        files = changed_files_of(forge, pr=pr)
        if files is None:
            log.info("BEEVERFORGE_DELIVERY_FILES_UNREAD [%s] %s — the forge did not say which "
                     "files its change touched, so no document is named", name, card)
            return None
        folders = _docs_folders(project, card)
        commit = str(forge.merge_commit_sha(pr=pr) or "")
        documents = {f.path: file_link_of(forge, path=f.path, commit=commit, pr=pr) for f in files
                     if f.how != REMOVED and prose_only([f.path], folders)}
        return Delivered(documents=documents,
                         only_documents=bool(prose_only([f.path for f in files], folders)))
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.info("BEEVERFORGE_DELIVERY_FILES_UNREAD [%s] %s — what its change delivered could not "
                 "be read (%s)", name, card, str(exc)[:160])
        return None


def _docs_folders(project, card: str) -> tuple[str, ...]:
    """The documentation folders the manifest of `card`'s repository declares, the platform's own
    when it cannot be read here."""
    from beeverforge.product.readiness import DOCS_FOLDERS, docs_folders

    try:
        from beeverforge.runtime.card_repo import manifest_of

        return docs_folders(manifest_of(project, card))
    except Exception as exc:  # noqa: BLE001 — the default folders are the rule every card is read by
        log.info("[%s] its documentation folders could not be read (%s); %s is used",
                 getattr(project, "name", "?"), str(exc)[:120], ", ".join(DOCS_FOLDERS))
        return tuple(DOCS_FOLDERS)
