"""The journey's synthetic product, registered on the local rows, with one change in two of its
repositories: what the two test files of the product stand on.

NOT A TEST FILE, so no shard owns it (CONTRIBUTING.md, "The shard table")."""

from __future__ import annotations

import os
from pathlib import Path

from beeverforge import namespace, preview
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from tests.journey import product as synthetic

CARD = "12"
BRANCH = "beeverforge/12"
#: what the change writes into each of the two, so a running preview can be asked for it
CHANGES = {
    "harbourline": ("harbourline/server.py", 'self.answer(200, {"ok": True})',
                    'self.answer(200, {"ok": True, "changed": "api"})'),
    "harbourline-web": ("web/index.html", "<h1>Harbourline bookings</h1>",
                        "<h1>Harbourline bookings, changed</h1>"),
}


class NothingRuns:
    """The preview runtime of a machine with no daemon: nothing runs, nothing to take down."""

    def watch(self, compose_project):
        return None

    def running(self):
        return []

    def down(self, compose_project, workdir):
        return []


def a_change_across_two_repositories(product, tmp_path: Path, monkeypatch) -> tuple[Project, str]:
    """The four repositories and the context registered, a pull request of card 12 open in web and
    in the booking service, and its preview offered."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.registry import ProjectRegistry

    # THE CLI'S OWN CONFIGURATION STAYS where the suite put it (its compose plugin is found there)
    # while HOME moves, so that each test keeps its own context repository
    docker_config = os.path.expanduser("~/.docker")
    for name, value in {"HOME": tmp_path / "home",
                        "BEEVERFORGE_PREVIEW_DOCKER_CONFIG": docker_config,
                        "BEEVERFORGE_REGISTRY": tmp_path / "registry.yaml",
                        "BEEVERFORGE_BOARD_DB": tmp_path / "board.db",
                        "BEEVERFORGE_REPO_CACHE": tmp_path / "cache",
                        "BEEVERFORGE_WORK_DIR": tmp_path / "work",
                        "BEEVERFORGE_LOG_DIR": tmp_path / "logs",
                        "BEEVERFORGE_METRICS_SINK": "sqlite",
                        "BEEVERFORGE_METRICS_DB": tmp_path / "metrics.db",
                        "BEEVERFORGE_PREVIEW_DOMAIN": "preview.localhost"}.items():
        monkeypatch.setenv(name, str(value))
    (tmp_path / "work").mkdir()
    # the context repository where `forge.local` keeps one (`LocalForge.clone_url`)
    kept = Path(namespace.operator_path(f"context/{synthetic.CONTEXT}.git"))
    kept.parent.mkdir(parents=True, exist_ok=True)
    synthetic.git(product.root, "clone", "-q", "--bare", str(product.context.remote), str(kept))
    registry = ProjectRegistry()
    for name, repo in product.repositories.items():
        ref = ProviderRef(kind="local", repo=name)
        registry.add(Project(name=name, repo_path=str(repo.checkout), tracker=ref, forge=ref,
                             product=ProductConfig(docs_repo=synthetic.CONTEXT)))
    project = registry.get("harbourline")

    forge, urls = build_forge(project), {}
    for name, (path, old, new) in CHANGES.items():
        tree = product.repositories[name].checkout
        synthetic.git(tree, "checkout", "-qb", BRANCH)
        text = (tree / path).read_text()
        assert old in text
        (tree / path).write_text(text.replace(old, new))
        synthetic.git(tree, "commit", "-qam", "card 12: the change")
        synthetic.git(tree, "checkout", "-q", "main")
        urls[name] = forge.open_pr(head=BRANCH, base="main", title="the change", body="",
                                   repo=name)
    preview.record(preview.Preview(
        project="harbourline", unit=CARD, cards=(CARD,), state=preview.OFFERED,
        pr_urls=tuple(urls.values()), branches={url: BRANCH for url in urls.values()},
        repos={url: name for name, url in urls.items()}))
    return project, CARD
