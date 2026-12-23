# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.onboarding import onboard as ob


def _registry(tmp_path, monkeypatch, *, docs_repo: str = "acme/demo-context") -> None:
    reg = tmp_path / "registry.yaml"
    entry = {"name": "demo", "repo_path": "https://github.com/acme/demo.git",
             "forge": {"kind": "github", "repo": "acme/demo"},
             "tracker": {"kind": "github", "repo": "acme/demo"}}
    if docs_repo:
        entry["product"] = {"docs_repo": docs_repo}
    reg.write_text(json.dumps({"projects": {"demo": entry}}))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(reg))


@pytest.fixture
def demo(tmp_path, monkeypatch):
    """A registered project `demo` whose repositories onboard in no time, against a forge that
    remembers every pull request it opened: asked again, it finds the open one, as `propose` does.
    `world.asked` is every repository onboarded, `world.broken` the ones whose clone fails."""
    _registry(tmp_path, monkeypatch)
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    world = SimpleNamespace(opened={}, asked=[], broken=set(), context_pr="", contexts=[])

    def source(project, repo, *, sandbox="container", stream=None, context_expected=None,
               abandoned=None, declared=()):
        world.asked.append((repo, sandbox))
        if stream is not None:
            stream("start", f"{repo}: cloning")
            stream("line", "4 passed")
        if repo in world.broken:
            return ob.RepoOutcome(repo=repo, detail=f"could not clone {repo}: access denied")
        existed = repo in world.opened
        world.opened.setdefault(repo, f"https://github.com/{repo}/pull/{len(world.opened) + 1}")
        return ob.RepoOutcome(repo=repo, ok=True, pr=world.opened[repo], existed=existed,
                              proof="proven", modules=3, questions=["which port does it serve?"],
                              detail="" if not existed else "already open")

    def context(project, *, sources, stream=None, records_folder=False, abandoned=None,
                passes=None):
        world.contexts.append(list(sources))
        existed = bool(world.context_pr)
        world.context_pr = world.context_pr or "https://github.com/acme/demo-context/pull/9"
        return ob.ContextOutcome(docs_repo=project.product.docs_repo, ok=True,
                                 pr=world.context_pr, backfill="deterministic",
                                 changed=not existed,
                                 detail="the context was already proposed" if existed
                                 else f"proposed — {world.context_pr}")

    monkeypatch.setattr(ob, "onboard_source_repo", source)
    monkeypatch.setattr(ob, "onboard_product_context", context)
    return world


def _shell() -> actions.Actor:
    return actions.Actor(id="ops", display="ops", via="cli", admin=True)


def _in_the_shell():
    """What `beeverforge onboard` sets around the row: the run happens in its process."""
    return ob.in_this_shell(lambda _kind, _text: None)


def _journal() -> list[dict]:
    from beeverforge.paths import events_file
    from beeverforge.registry import ProjectRegistry

    path = events_file(ProjectRegistry().get("demo"), ob.ONBOARDING)
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] \
        if path.exists() else []
