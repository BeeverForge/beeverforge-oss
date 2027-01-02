"""What stands around the words of a pass on an open pull request, measured before it starts.

The review comments of a pass take what the rest of its prompt leaves (`review/threads.py`), and the
pull request is told which were carried BEFORE the pass runs, often in another box. So the rest is
measured here, from what that pass will be handed: the card, the project's rules as its checkout
has them, and the product's documents it is lent.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from beeverforge.util.room import UNREAD

if TYPE_CHECKING:
    from beeverforge.adapters.agent.base import Around

log = logging.getLogger(__name__)


def around_a_pass(project, card: str) -> Around | None:
    """The rest of the prompt of a pass over `card`, or None when it could not be measured: the
    cause is logged and the comments keep the ceilings they had, so the pass runs as before.

    READS ONLY: what it is lent of the product's documents is given back here, and is not recorded
    as what the card's run was lent."""
    # Not above: a workflow imports this module, and the agents' package reads a file as it loads.
    from beeverforge.adapters.agent.base import around_the_words
    from beeverforge.factory import resolve_repo_path
    from beeverforge.knowledge.pipeline import discard_fetched_bundle, generate_bundle_for
    from beeverforge.loader import load_manifest
    from beeverforge.orchestrator import operator_guidelines
    from beeverforge.orchestrator.context import build_context
    from beeverforge.policy.profiles import resolve_profile
    from beeverforge.runtime import card_repo, product_material, start_scope

    material = bundle = None
    try:
        project, key = card_repo._runner_view(project, card)  # C-18: the card's own repository
        root = resolve_repo_path(project, cache_key=key)
        manifest = load_manifest(project, repo_root=root)
        bundle = generate_bundle_for(root) if manifest.knowledge_map else None
        ticket = start_scope.tracker_of(project).get_ticket(card)
        material = product_material.lend(project, ticket, for_a_run=False)
        if material is not None and material.host_dir is not None and not material.unread:
            material.in_box = str(material.host_dir)
        operator = operator_guidelines.gather().dir
        return around_the_words(build_context(
            manifest, root, ticket, profile=resolve_profile(manifest.profile, project_dir=root),
            operator_root=str(operator) if operator else None,
            reference_root=str(operator) if operator else None, knowledge_bundle_dir=bundle,
            product=material.for_the_brief() if material is not None else None,
            records=product_material.lent_records(material, ticket)))
    except Exception as exc:  # noqa: BLE001 — the comments are handed as before, and the log says why
        log.warning("%s — what stands around the review comments of a pass over %s could not be "
                    "measured (%s); their ceilings of before stand", UNREAD, card, str(exc)[:200])
        return None
    finally:
        product_material.give_back(material)
        discard_fetched_bundle(bundle)
