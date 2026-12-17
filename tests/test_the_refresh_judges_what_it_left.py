"""A refresh of the code map judges what it left: the map its readers will be given, and the modules
whose description does not match the code.

A ROUND THAT PUBLISHED WAS COUNTED AS A ROUND THAT WORKED. On a deployment a refresh published, and
the map it left was one no reader was given (`staleness.is_trustworthy` said no); the next rounds
did the same, and nobody heard. Descriptions behind were the same story one level down: a round
that ran out of time leaves some for the next, which is normal; a module that is never described,
round after round, is not, and was said nowhere but in a gap of a file nobody reads.

  1. the generator: a map made from a tree never holds a link that does not resolve in it;
  2. after a round, what is live is judged against the round's checkout, and a map its readers
     will not be given is a failure with its cause in words — files moved, links that do not
     resolve, over the ceiling and by how much — which the engine tries again and then tells;
  3. descriptions behind are remembered in the bundle's manifest: while they shrink, silence;
     when they do not, the operators are told once, with the numbers and the reason per module;
  4. the whole story replayed: a bundle many merges behind, with duplicates, under a short time
     limit, ends with one fresh description per module, no dangling link, and silence; an author
     that always fails ends with exactly one notice.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from beeverforge.knowledge import build_bundle, rounds
from beeverforge.knowledge.bundle import BundleOverCeiling, compute_checksums
from beeverforge.knowledge.check import FRESH, check_concepts
from beeverforge.knowledge.contracts import Concept, ConceptSource, OkfManifest
from beeverforge.knowledge.okf import (
    OKF_INDEX_FILE,
    read_concepts,
    read_manifest,
    render_index,
    write_okf,
)
from beeverforge.knowledge.staleness import is_trustworthy
from beeverforge.onboarding import onboard
from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
from tests.test_knowledge_pipeline import _client_repo, _context_repo, _git, _patch_activity

MODULES = ("billing", "core", "shipping")
SUBPATH = ".okf/repos/owner--repo"


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


# ── 1. the generator ────────────────────────────────────────────────────────────────────────────

def test_a_map_made_from_a_tree_holds_no_link_that_does_not_resolve_in_it(tmp_path):
    """A source file that is a link to nothing was a key file of its module and a file the map
    tracks: a map that could never be trusted — stale and orphaned the moment it was made."""
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "ok.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    os.symlink("missing.py", tmp_path / "a" / "gone.py")

    bundle = build_bundle(tmp_path, commit="c", generated_at="t")

    assert [m.key_files for m in bundle.module_map.modules] == [["a/ok.py"]]
    assert is_trustworthy(bundle, tmp_path)


# ── 2. the map its readers will be given ────────────────────────────────────────────────────────

def _mapped(tmp_path: Path) -> tuple[Path, Path]:
    """`(the live bundle, the checkout)`: a map written from the checkout as it is."""
    from beeverforge.knowledge.bundle import write_bundle_dir

    code = tmp_path / "code"
    for module in MODULES:
        (code / module).mkdir(parents=True)
        (code / module / "rules.py").write_text("def rule():\n    return 1\n", encoding="utf-8")
    live = tmp_path / "live"
    write_bundle_dir(build_bundle(code, commit="c1", generated_at="t"), live, force=True)
    return live, code


def test_a_map_that_matches_the_checkout_is_served_and_says_nothing(tmp_path):
    from beeverforge.knowledge.judged import why_not_served

    live, code = _mapped(tmp_path)

    assert why_not_served(live, code) == ""


def test_a_map_behind_the_checkout_says_which_files_moved(tmp_path):
    from beeverforge.knowledge.judged import why_not_served

    live, code = _mapped(tmp_path)
    (code / "core" / "rules.py").write_text("def rule():\n    return 2\n", encoding="utf-8")
    (code / "core" / "more.py").write_text("x = 1\n", encoding="utf-8")
    (code / "billing" / "rules.py").unlink()

    why = why_not_served(live, code)

    assert why.startswith("the map that is live does not match the code it was refreshed from")
    assert ("since it was made, 1 file changed (`core/rules.py`), 1 added (`core/more.py`), "
            "1 gone (`billing/rules.py`); links that do not resolve: `billing/rules.py`") in why


def test_no_map_at_all_is_said(tmp_path):
    from beeverforge.knowledge.judged import why_not_served

    assert why_not_served(None, tmp_path) == "no map is published for it"


def test_a_map_over_its_ceiling_says_by_how_much(tmp_path):
    from beeverforge.knowledge.judged import why_not_served

    live, code = _mapped(tmp_path)
    (code / "core" / "rules.py").write_text("def rule():\n    return 2\n", encoding="utf-8")
    over = BundleOverCeiling("the knowledge bundle would be 9,999,999 bytes", over=1_234)

    why = why_not_served(live, code, over=over)

    assert why.startswith("the map of this tree is 1,234 bytes over the ceiling its readers read "
                          "to, so it was not published")
    assert "since it was made, 1 file changed (`core/rules.py`)" in why


# ── the refresh, end to end ─────────────────────────────────────────────────────────────────────

def _commit(work: Path, message: str) -> None:
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", message)
    _git(work, "push", "-q", "origin", "main")


def _a_product(tmp_path: Path, monkeypatch):
    """A client repository of three modules, a context repository, the refresh wired to both, and
    every notice to the operators recorded."""
    from beeverforge.runtime import ready

    remote, work = _client_repo(tmp_path)
    (work / "core" / "__init__.py").unlink()
    for module in MODULES:
        (work / module).mkdir(exist_ok=True)
        (work / module / "rules.py").write_text("def rule():\n    return 1\n", encoding="utf-8")
    _commit(work, "three modules")
    context = _context_repo(tmp_path, with_docs=False)
    acts = _patch_activity(monkeypatch, tmp_path, remote, context)
    told: list[str] = []
    monkeypatch.setattr(ready, "tell_the_operators",
                        lambda project, card, sentence: told.append(sentence) or True)
    return acts, work, context, told


def _live(tmp_path: Path, context: Path, name: str) -> Path:
    where = tmp_path / name
    subprocess.run(["git", "clone", "-q", str(context), str(where)], check=True,
                   capture_output=True)
    return where / SUBPATH


def _seed(tmp_path: Path, context: Path, work: Path, *, twins: int) -> None:
    """The bundle as an old backfill left it: `twins` machine descriptions of each module, each
    under its own title, none recording its module — pushed into the context repository."""
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(context), str(seed)], check=True,
                   capture_output=True)
    bundle = seed / SUBPATH
    fps = {c.file: c.sha256 for c in compute_checksums(work)}
    concepts = [Concept(type="service", title=f"{module} as read the {n} time", status="draft",
                        generated_by="machine:backfill", generated_at=f"2026-01-0{n}T00:00:00Z",
                        what_it_does="as it was read",
                        sources=[ConceptSource(path=f"{module}/rules.py",
                                               fingerprint=fps[f"{module}/rules.py"])])
                for module in MODULES for n in range(1, twins + 1)]
    manifest = OkfManifest(source_commit="old", generated_at="2026-01-01T00:00:00Z")
    write_okf(bundle, manifest=manifest, concepts=concepts)
    (bundle / OKF_INDEX_FILE).write_text(render_index(manifest, read_concepts(bundle)),
                                         encoding="utf-8")
    _git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "an old backfill")
    _git(seed, "push", "-q", "origin", "HEAD")


def _author(monkeypatch, clock: Clock | None = None, *, fails: bool = False) -> list[str]:
    """The agent: describes the module the prompt names, citing its rules, under a title of its
    own each time — or, `fails`, answers nothing readable. Each pass takes 400 seconds."""
    asked: list[str] = []

    def ask(prompt: str) -> str:
        asked.append(prompt)
        if clock is not None:
            clock.now += 400
        if fails:
            return "I would rather not."
        module = prompt.split("`", 2)[1]
        return json.dumps({"type": "service", "title": f"{module}, read on pass {len(asked)}",
                           "what_it_does": "as read today",
                           "business_rules": [{"text": "it rules",
                                               "cites": [f"{module}/rules.py:2"]}]})

    monkeypatch.setattr(onboard, "semantic_pass_for",
                        lambda project, source: (ask, "fake-harness"))
    monkeypatch.setattr(onboard, "_concept_budget", lambda project, source: 10)
    return asked


def _round(acts, clock: Clock) -> str:
    """One refresh under a short limit: two agent passes fit, the third does not."""
    with rounds.running(rounds.Round(900, clock=clock)):
        return acts._do_refresh_knowledge(KnowledgeRefreshInput(project="p"))


def _merges(work: Path, n: int) -> None:
    for i in range(n):
        for module in MODULES:
            (work / module / "rules.py").write_text(f"def rule():\n    return {i + 2}\n",
                                                    encoding="utf-8")
        _commit(work, f"merge {i}")


def test_a_round_whose_map_its_readers_will_not_be_given_fails_with_its_cause(tmp_path,
                                                                              monkeypatch):
    """The push was taken and nothing reached the context repository: the round published, by its
    own account, and no reader is given its map. A failure, with the cause."""
    from beeverforge.knowledge import pipeline

    acts, _work, _context, _told = _a_product(tmp_path, monkeypatch)
    monkeypatch.setattr(pipeline, "publish_bundle", lambda *a, **k: True)

    said = _round(acts, Clock())

    assert said == "failed; the code map published for this refresh is not one its readers " \
                   "will be given: no map is published for it"


def test_a_map_over_its_ceiling_is_a_failure_that_says_by_how_much(tmp_path, monkeypatch):
    import beeverforge.knowledge as knowledge

    acts, work, _context, _told = _a_product(tmp_path, monkeypatch)
    assert _round(acts, Clock()).startswith("published")
    _merges(work, 1)

    def over(bundle, repo_path, **kwargs):
        raise BundleOverCeiling("the knowledge bundle would be 9,999,999 bytes", over=4_096)

    monkeypatch.setattr(knowledge, "write_bundle", over)

    said = _round(acts, Clock())

    assert said.startswith("failed; the code map published for this refresh is not one its "
                           "readers will be given: the map of this tree is 4,096 bytes over the "
                           "ceiling its readers read to, so it was not published"), said
    assert "since it was made, 3 files changed" in said


# ── 3. descriptions behind: silence while they shrink, one notice when they do not ──────────────

def test_while_what_is_behind_shrinks_nothing_is_said():
    from beeverforge.knowledge.behind import WAITING, remember

    memory, tell = remember(None, {"a": WAITING, "b": WAITING, "c": WAITING}, at="r1")
    for now in ({"b": WAITING, "c": WAITING}, {"c": WAITING}):
        memory, tell = remember(memory, now, at="r")
        assert not tell
    memory, tell = remember(memory, {}, at="r4")
    assert memory is None and not tell, "a healthy round clears the memory"


def test_what_is_behind_and_does_not_shrink_is_said_once_per_episode():
    from beeverforge.knowledge.behind import STUCK_ROUNDS, UNREADABLE, remember

    memory, told = None, []
    for n in range(STUCK_ROUNDS + 3):
        memory, tell = remember(memory, {"core": UNREADABLE}, at=f"r{n}")
        told.append(tell)
    assert told.count(True) == 1 and told.index(True) == STUCK_ROUNDS - 1
    assert memory.modules["core"].rounds == STUCK_ROUNDS + 3
    memory, _ = remember(memory, {}, at="healthy")
    for n in range(STUCK_ROUNDS):
        memory, tell = remember(memory, {"core": UNREADABLE}, at=f"again {n}")
    assert tell, "a new episode is said again"


def test_a_count_that_grows_is_said():
    from beeverforge.knowledge.behind import STUCK_ROUNDS, WAITING, remember

    memory, tells = None, []
    for n in range(1, STUCK_ROUNDS + 1):
        memory, tell = remember(memory, {f"m{i}": WAITING for i in range(n)}, at=f"r{n}")
        tells.append(tell)
    assert tells == [False] * (STUCK_ROUNDS - 1) + [True]


def test_the_notice_carries_the_numbers_and_the_reason_per_module():
    from beeverforge.knowledge.behind import NO_AGENT, REFUSED, UNOWNED, UNREADABLE, remember
    from beeverforge.runtime.ready import descriptions_behind_said

    now = {"core": UNREADABLE, "billing": REFUSED, "shipping": NO_AGENT, "docs/x.py": UNOWNED}
    memory = None
    for n in range(3):
        memory, _ = remember(memory, now, at=f"r{n}")
    project = type("P", (), {"name": "acme", "language": "en"})()

    said = descriptions_behind_said(project, source="acme/app", memory=memory)

    assert said.startswith("The descriptions of the code of acme/app are not catching up: for 3 "
                           "refreshes in a row the areas with no description that matches the "
                           "code did not go down, and 4 are left. ")
    for words, area in (("The agent's pass failed", "billing"),
                        ("the agent's answer could not be read", "core"),
                        ("no module of the map owns the files it cites", "docs/x.py"),
                        ("no agent is configured to write a description", "shipping")):
        assert f"{words}: `{area}` (3 refreshes)" in said, said


def test_the_renewal_records_why_each_module_is_behind(tmp_path, monkeypatch):
    from beeverforge.knowledge.behind import UNREADABLE
    from beeverforge.onboarding.renew import renew_concepts
    from tests.test_a_module_has_one_description import _bundle, _fps, _harness, _machine, _repo

    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = _bundle(tmp_path, [_machine("Billing", "billing/rules.py", fps=fps),
                                _machine("Shipping", "shipping/rules.py", fps=fps)])
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    _harness(monkeypatch, {})        # every answer unreadable

    renewal = renew_concepts(None, bundle, repo, commit="c2", generated_at="2026-03-01T00:00:00Z")

    assert renewal.behind == {"billing": UNREADABLE}
    assert read_manifest(bundle).behind.modules["billing"].why == UNREADABLE



def test_a_round_with_nothing_behind_clears_the_memory_and_publishes_the_clearing(tmp_path,
                                                                                   monkeypatch):
    """Every description matches the code, so the round has nothing to write but the clearing:
    without it the memory of an episode that ended stays live, and the next one is never said."""
    from beeverforge.knowledge.behind import UNREADABLE, remember
    from beeverforge.onboarding.renew import renew_concepts
    from tests.test_a_module_has_one_description import _fps, _machine, _no_harness, _repo

    repo = _repo(tmp_path)
    fps = _fps(repo)
    bundle = tmp_path / "bundle"
    memory, _ = remember(None, {"billing": UNREADABLE}, at="r1")
    manifest = OkfManifest(source_commit="c1", behind=memory)
    write_okf(bundle, manifest=manifest,
              concepts=[_machine("Billing", "billing/rules.py", fps=fps, module="billing")])
    assert read_manifest(bundle).behind is not None, "the memory is written and read back"
    _no_harness(monkeypatch)
    renew_concepts(None, bundle, repo, commit="c1", generated_at="2026-03-01T00:00:00Z")
    manifest = read_manifest(bundle).model_copy(update={"behind": memory})
    write_okf(bundle, manifest=manifest, concepts=[])     # the inventory is taken: only the memory

    renewal = renew_concepts(None, bundle, repo, commit="c1", generated_at="2026-03-02T00:00:00Z")

    assert renewal.cleared and renewal.wrote and renewal.behind == {}
    assert read_manifest(bundle).behind is None

# ── 4. the whole story ──────────────────────────────────────────────────────────────────────────

def _one_fresh_description_per_module(live: Path, checkout: Path) -> dict[str, list[str]]:
    report = check_concepts(live, checkout)
    by_module: dict[str, list[str]] = {}
    for concept, check in zip(read_concepts(live), report.concepts, strict=True):
        by_module.setdefault(concept.sources[0].path.split("/")[0], []).append(check.verdict)
    return by_module


def _dangling(live: Path) -> list[str]:
    links = re.findall(r"\]\(([^)\s]+)\)", (live / OKF_INDEX_FILE).read_text(encoding="utf-8"))
    return [link for link in links if not (live / link).is_file()]


@pytest.mark.parametrize("twins", [3])
def test_a_bundle_many_merges_behind_with_twins_ends_with_one_fresh_description_each(
        tmp_path, monkeypatch, twins):
    from beeverforge.knowledge.bundle import read_bundle_dir

    acts, work, context, told = _a_product(tmp_path, monkeypatch)
    assert _round(acts, Clock()).startswith("published")       # the map, first
    _seed(tmp_path, context, work, twins=twins)
    _merges(work, 5)
    clock = Clock()
    asked = _author(monkeypatch, clock)

    words = [_round(acts, clock) for _ in range(4)]

    assert all(not w.startswith("failed") for w in words), words
    assert len(asked) == len(MODULES), "each module is described once, two a round"
    live = _live(tmp_path, context, "after")
    checkout = tmp_path / "checkout"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "remote.git"), str(checkout)],
                   check=True, capture_output=True)
    assert _one_fresh_description_per_module(live, checkout) == {m: [FRESH] for m in MODULES}
    assert _dangling(live) == []
    assert is_trustworthy(read_bundle_dir(live), checkout)
    assert read_manifest(live).behind is None
    assert told == [], "a backlog that shrinks is said to nobody"


def test_an_author_that_always_fails_is_said_exactly_once(tmp_path, monkeypatch):
    acts, work, context, told = _a_product(tmp_path, monkeypatch)
    assert _round(acts, Clock()).startswith("published")
    _seed(tmp_path, context, work, twins=1)
    _merges(work, 1)
    _author(monkeypatch, fails=True)

    words = [_round(acts, Clock()) for _ in range(6)]

    assert all(not w.startswith("failed") for w in words), words
    [notice] = told
    assert "and 3 are left" in notice
    assert ("The agent's answer could not be read: `billing` (3 refreshes), `core` (3 refreshes), "
            "`shipping` (3 refreshes)") in notice, notice
