"""#1438: a deployment whose box is local walks the promotion chain, parks at the production gate and
releases on an approval, and the doctor no longer refuses the chain it can walk.

WHAT WAS WRONG. `_run_promotion` ran a promotion phase only on a remote box and refused every other
by name, after the merge (#172); the core ships no remote runner. So a `--runtime local` deployment
whose manifest declared `environments:` could not release to production through the panel at all,
`beeverforge doctor` failed `post_merge` for it before the first card, and the panel's production
approval could not be reached by the browser tests that need it
(BeeverForge/beeverforge-panel#459).

WHAT IS HELD HERE:
  1. the doctor passes a chain on a local box, with or without a deploy watch, and everything it
     read before still reads so (a remote box, a local box with no chain, a box nothing can name);
  2. THE WALK, with nothing faked that the project controls: a real git repository with a real
     manifest, the local tracker and the local forge, a real HTTP answer at the `health_url`.
     `staging` parks at the production gate and tags nothing; `release` tags, observes production
     and ends the job `done`; a production that does not answer is held, not called live;
  3. the card's own repository is the one whose manifest is read (C-18).

The wait for a pending deploy and the stop are held in `test_every_activity_hears_a_stop.py`.
"""

from __future__ import annotations

import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
import yaml
from vendor_addons import install

from beeverforge import doctor, namespace
from beeverforge.adapters.sandbox.registry import BoxTraits, no_local_adapter
from beeverforge.contracts import JobState
from beeverforge.contracts.manifest import Environment, Manifest
from tests import the_git_bed
from tests.pinned_probes import a_fully_pinned_probe_set
from tests.the_git_bed import a_repository_with_files

LOCAL_BOXES = ("worktree", "container")
VERSION = "1.0.0"

#: A synthetic REMOTE box, served through the same entry-point group a stranger's add-on uses, so
#: "a remote box still reads ok" asks the real registry and not a stub of it.
ORBIT = BoxTraits("orbit", remote=True, honours_image=True, idempotent=False, streams=False,
                  isolates_resources=True, transfers_state=True)


class _Point:
    def __init__(self, name, obj):
        self.name, self._obj = name, obj

    def load(self):
        return self._obj


@pytest.fixture
def orbit(monkeypatch):
    install(monkeypatch, declared_rows=False,
            extra=(_Point("box.orbit",
                          lambda: (ORBIT, no_local_adapter("orbit"), lambda **kw: None)),))


def _manifest(**over) -> Manifest:
    """A REAL manifest that meets the floor, so the only thing a finding can be about is `over`."""
    return Manifest.model_validate({
        "version": 1, "base_branch": "main",
        "validate": {"test": "pytest -q",
                     "security": {"command": "bandit -q -r .", "advisory": True}},
        **over,
    })


CHAIN = {"environments": {"staging": Environment(deploy_ref="staging"),
                          "prod": Environment(deploy_ref="prod")},
         "promote": ["staging", "prod"]}
WATCH = {"post_merge_deploy": {"workflow": "deploy.yml", "env": "dev"}}


def _post_merge(manifest: Manifest, box: str | None) -> doctor.Finding:
    """The `post_merge` finding the REAL `diagnose` renders, every other probe pinned green."""
    probes = a_fully_pinned_probe_set(manifest=lambda: manifest,
                                      sandbox=(lambda: box) if box is not None else None)
    [found] = [f for f in doctor.diagnose(probes).findings if f.check == "post_merge"]
    return found


# ── 1. the doctor ───────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("over", [{}, WATCH], ids=["a-chain", "a-chain-and-a-watch"])
@pytest.mark.parametrize("box", LOCAL_BOXES)
def test_the_doctor_passes_a_promotion_chain_on_a_local_box(box, over):
    found = _post_merge(_manifest(**CHAIN, **over), box)

    assert found.ok, f"a chain the {box!r} box walks was refused: {found.message}"
    assert "staging, prod" in found.message, found.message


@pytest.mark.parametrize("box", LOCAL_BOXES)
def test_the_verdict_is_ready_on_that_manifest(box):
    probes = a_fully_pinned_probe_set(manifest=lambda: _manifest(**CHAIN), sandbox=lambda: box)

    assert doctor.diagnose(probes).ok


def test_a_remote_box_with_the_same_chain_is_still_ok(orbit):
    found = _post_merge(_manifest(**CHAIN), "orbit")

    assert found.ok, found.message
    assert "promotion chain observes staging, prod" in found.message


@pytest.mark.parametrize("box", LOCAL_BOXES)
def test_a_local_box_without_environments_is_still_ok(box):
    assert _post_merge(_manifest(), box).ok
    assert _post_merge(_manifest(**WATCH), box).ok


@pytest.mark.parametrize("box", [None, "no-such-box"], ids=["no-box-probe", "an-unknown-box"])
def test_a_box_nothing_can_name_reads_as_it_did_before(box):
    assert _post_merge(_manifest(**CHAIN), box).ok


# ── 2. the walk, nothing faked that the project controls ────────────────────────────────────────

class _Health(BaseHTTPRequestHandler):
    """The deployment's own answer at its `health_url`: 200, or 503 while `up` is False."""

    up = True

    def do_GET(self):  # noqa: N802 — the name http.server asks for
        self.send_response(200 if type(self).up else 503)
        self.end_headers()

    def log_message(self, *args):
        pass


def _git(repo, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                           "-c", "commit.gpgSign=false", *args], cwd=repo, check=True,
                          capture_output=True, text=True).stdout


git_bed = the_git_bed.git_bed


@pytest.fixture
def world(tmp_path, monkeypatch, git_bed):
    """A deployment: its registry and local board, the project's repository with a manifest whose
    chain is production alone, and a health endpoint that answers."""
    for name, value in {"BEEVERFORGE_BOARD_DB": "board.db", "BEEVERFORGE_REGISTRY": "reg.yaml",
                        "BEEVERFORGE_LOG_DIR": "logs", "BEEVERFORGE_STATE_DIR": "state",
                        "BEEVERFORGE_METRICS_DB": "metrics.db",
                        "BEEVERFORGE_REPO_CACHE": "cache"}.items():
        monkeypatch.setenv(name, str(tmp_path / value))
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    _Health.up = True
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    repo = a_repository_with_files(git_bed, tmp_path / "acme", {namespace.MANIFEST: yaml.safe_dump({
        "version": 1, "base_branch": "main",
        "validate": {"test": "pytest -q", "security": "true"},
        "environments": {"prod": {"health_url": f"http://127.0.0.1:{server.server_port}/health"}},
        "prod_approvers": ["ana"],
    })})
    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(repo), language="en",
                         tracker=ProviderRef(kind="local", repo="acme", options={})))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    card = build_tracker(project).create_ticket(title="a change", body="body", author="ana")
    yield SimpleNamespace(project=project, repo=repo, issue=str(card).lstrip("#"), health=_Health)
    server.shutdown()
    forget_board()


def _promote(w, phase, box, **env):
    from beeverforge.runtime.temporal import activities

    return activities._run_promotion("acme", w.issue, phase, env, "run-1", sandbox=box)


_APPROVED = {"BEEVERFORGE_RELEASE_VERSION": VERSION, "BEEVERFORGE_RELEASE_APPROVER": "ana",
             "BEEVERFORGE_RELEASE_COMMENT": "ship it"}


@pytest.mark.parametrize("box", LOCAL_BOXES)
def test_staging_on_a_local_box_parks_at_the_production_gate_and_tags_nothing(world, box):
    result = _promote(world, "staging", box)

    assert result.state is JobState.AWAITING_PROD_APPROVAL, result
    assert [h.state for h in result.handed_back][-1] is JobState.AWAITING_PROD_APPROVAL
    assert _git(world.repo, "tag", "--list").strip() == "", "production was tagged before an approval"


@pytest.mark.parametrize("box", LOCAL_BOXES)
def test_an_approval_on_a_local_box_tags_production_observes_it_and_ends_the_job_done(world, box):
    _promote(world, "staging", box)

    result = _promote(world, "release", box, **_APPROVED)

    assert result.state is JobState.DONE, result
    assert _git(world.repo, "tag", "--list").split() == [f"v{VERSION}"]


def test_a_production_that_does_not_answer_is_held_and_not_called_live(world):
    _promote(world, "staging", "worktree")
    world.health.up = False

    result = _promote(world, "release", "worktree", **_APPROVED)

    assert result.state is JobState.ON_HOLD and result.note == "prod rollback", result
    assert JobState.DONE not in [h.state for h in result.handed_back]


@pytest.mark.parametrize("missing", ["BEEVERFORGE_RELEASE_VERSION", "BEEVERFORGE_RELEASE_APPROVER"])
def test_a_release_missing_what_the_approval_hands_over_names_it_and_tags_nothing(world, missing):
    """The workflow always hands the version and the approver; a caller that did not is a defect to
    be seen, not a release of nothing, or by nobody."""
    given = {k: v for k, v in _APPROVED.items() if k != missing}

    with pytest.raises(KeyError, match=missing):
        _promote(world, "release", "worktree", **given)
    assert _git(world.repo, "tag", "--list").strip() == ""


def test_a_remote_box_still_runs_the_promotion_as_its_own_task(world, orbit, monkeypatch):
    from beeverforge.runtime.temporal import activities

    ran, launched = [], []
    monkeypatch.setattr(activities, "_promote_on_this_worker", lambda *args: ran.append(args))
    monkeypatch.setattr(activities, "_remote_launch",
                        lambda *args, **kw: launched.append(kw) or "in its box")

    got = _promote(world, "staging", "orbit")

    assert got == "in its box" and ran == []
    [launch] = launched
    assert launch["extra_env"]["BEEVERFORGE_PROMOTE_PHASE"] == "staging"


# ── 3. the card's own repository ────────────────────────────────────────────────────────────────

def test_the_promotion_runner_fetches_the_repository_under_the_key_it_was_given(world, monkeypatch):
    """C-18. A card of another repository of the product is fetched under a key of its own: under
    the project's, it would replace the default repository's checkout with the other's."""
    from beeverforge import factory

    asked = []
    monkeypatch.setattr(factory, "resolve_repo_path",
                        lambda project, **kw: asked.append(kw.get("cache_key")) or world.repo)

    factory.build_promotion_runner(world.project, world.issue, repo_key="acme--other")
    factory.build_promotion_runner(world.project, world.issue)

    assert asked == ["acme--other", None], asked


def test_the_worker_hands_the_runner_the_key_of_the_cards_own_repository(world, monkeypatch):
    from beeverforge import factory
    from beeverforge.runtime.temporal import activities

    seen = []
    monkeypatch.setattr(activities, "_runner_view", lambda project, ref: (project, "acme--other"))
    monkeypatch.setattr(factory, "build_promotion_runner",
                        lambda project, issue, **kw: seen.append(kw) or SimpleNamespace(
                            promote=lambda ref: "walked", sleep=None))

    walked = activities._promote_on_this_worker(world.project, world.issue, "staging", {})

    assert walked == "walked"
    assert seen == [{"repo_key": "acme--other"}], seen
